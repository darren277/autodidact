"""Schema migrations: models and migrations agree, and pre-migrations databases are adopted safely."""
import os

import pytest
import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from flask import Flask
from flask_migrate import Migrate

from database import db
from settings import POSTGRES_HOST, POSTGRES_PASS, POSTGRES_PORT, POSTGRES_USER

MIGRATIONS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "migrations")


def test_models_match_migrations(app):
    """Fails if a model changed without a migration: run `flask --app main db migrate`."""
    with app.app_context():
        with db.engine.connect() as conn:
            assert compare_metadata(MigrationContext.configure(conn), db.metadata) == []


@pytest.fixture
def scratch_app(app):
    """A second app bound to a throwaway database, to exercise adoption from scratch."""
    name = "autodidact_test_scratch"
    admin = sa.create_engine(f"postgresql+psycopg2://{POSTGRES_USER}:{POSTGRES_PASS}@{POSTGRES_HOST}:{POSTGRES_PORT}/postgres",
                             isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(sa.text(f"DROP DATABASE IF EXISTS {name}"))
        c.execute(sa.text(f"CREATE DATABASE {name}"))
    scratch = Flask("scratch")
    scratch.config["SQLALCHEMY_DATABASE_URI"] = (
        f"postgresql+psycopg2://{POSTGRES_USER}:{POSTGRES_PASS}@{POSTGRES_HOST}:{POSTGRES_PORT}/{name}")
    db.init_app(scratch)
    Migrate(scratch, db, directory=MIGRATIONS)
    yield scratch
    with scratch.app_context():
        db.engine.dispose()
    with admin.connect() as c:
        c.execute(sa.text(f"DROP DATABASE IF EXISTS {name}"))


def _legacy_create_all():
    """What `create_tables` produced before migrations: the baseline tables, via create_all."""
    from utils.db_migrations import baseline_metadata
    baseline_metadata().create_all(db.engine)


def test_baseline_metadata_matches_migration_0001(scratch_app):
    """The replayed baseline equals what `upgrade 0001` really builds."""
    from flask_migrate import upgrade
    from utils.db_migrations import baseline_metadata
    with scratch_app.app_context():
        upgrade(revision="0001")
        with db.engine.connect() as conn:
            assert compare_metadata(MigrationContext.configure(conn), baseline_metadata()) == []


def test_legacy_database_missing_new_tables_is_adopted(scratch_app):
    from utils.db_migrations import upgrade_database
    with scratch_app.app_context():
        _legacy_create_all()  # the pre-migrations way...
        db.session.execute(sa.text("DROP TABLE google_credential; DROP TABLE user_identity"))  # ...from before today
        db.session.execute(sa.text("INSERT INTO course (title) VALUES ('kept')"))
        db.session.commit()

        upgrade_database()  # adopt at the baseline, then apply every later migration

        with db.engine.connect() as conn:
            head = conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar()
            assert compare_metadata(MigrationContext.configure(conn), db.metadata) == []  # fully current
        assert head != "0001" or len(os.listdir(os.path.join(MIGRATIONS, "versions"))) == 1
        names = set(sa.inspect(db.engine).get_table_names())
        assert {"google_credential", "user_identity", "deck"} <= names
        assert db.session.execute(sa.text("SELECT title FROM course")).scalar() == "kept"


def test_drifted_legacy_database_is_refused(scratch_app):
    from utils.db_migrations import SchemaDriftError, upgrade_database
    with scratch_app.app_context():
        _legacy_create_all()
        db.session.execute(sa.text("ALTER TABLE lesson ADD COLUMN legacy_flag boolean"))
        db.session.commit()
        with pytest.raises(SchemaDriftError, match="legacy_flag"):
            upgrade_database()
        assert "alembic_version" not in sa.inspect(db.engine).get_table_names()


def test_0003_refuses_to_drop_a_legacy_quiz_table_with_rows(scratch_app):
    from utils.db_migrations import upgrade_database
    from flask_migrate import upgrade
    with scratch_app.app_context():
        upgrade(revision="0002")
        with db.engine.begin() as conn:
            conn.execute(sa.text("INSERT INTO quiz (content) VALUES ('old')"))
        with pytest.raises(SystemExit):  # Flask-Migrate logs the error and exits 1, stopping a deploy
            upgrade_database()
        assert sa.inspect(db.engine).has_table("quiz")

        with db.engine.begin() as conn:
            conn.execute(sa.text("DELETE FROM quiz"))
        upgrade_database()
        assert not sa.inspect(db.engine).has_table("quiz")


def test_0005_moves_json_objectives_and_prerequisites_into_rows_and_back(scratch_app):
    """Lesson objectives and lesson/module prerequisite ids become rows; the downgrade restores them."""
    import json
    from flask_migrate import downgrade, upgrade
    with scratch_app.app_context():
        upgrade(revision="0004")
        with db.engine.begin() as c:
            c.execute(sa.text("INSERT INTO course (id, title, prerequisites) VALUES (1, 'C', '[\"basic algebra\"]')"))
            c.execute(sa.text("INSERT INTO module (id, title, course_id, prerequisites) VALUES "
                              "(1, 'M1', 1, NULL), (2, 'M2', 1, '[1, 2, 99]')"))  # self and unknown ids skipped
            c.execute(sa.text(
                "INSERT INTO lesson (id, title, module_id, learning_objectives, prerequisites) VALUES "
                "(1, 'L1', 1, '[\"Define a variable\", \"  \", \"Explain types\"]', NULL), "
                "(2, 'L2', 1, 'not json', '[\"1\", 1, \"x\"]'), "             # digit strings ok, dupes once
                "(3, 'L3', 2, NULL, '{\"not\": \"a list\"}')"))

        upgrade(revision="0005")
        with db.engine.connect() as c:
            objectives = c.execute(sa.text(
                'SELECT lesson_id, statement, "order", blooms_level FROM learning_objective ORDER BY id')).all()
            assert [tuple(r) for r in objectives] == [(1, "Define a variable", 1, None), (1, "Explain types", 2, None)]
            assert c.execute(sa.text("SELECT lesson_id, prerequisite_id FROM lesson_prerequisite")).all() == [(2, 1)]
            assert c.execute(sa.text("SELECT module_id, prerequisite_id FROM module_prerequisite")).all() == [(2, 1)]
            assert c.execute(sa.text("SELECT requirements FROM course")).scalar() == '["basic algebra"]'
            cols = {col["name"] for col in sa.inspect(c).get_columns("lesson")}
            assert not {"learning_objectives", "prerequisites"} & cols

        downgrade(revision="0004")
        with db.engine.connect() as c:
            lessons = dict(c.execute(sa.text("SELECT id, learning_objectives FROM lesson")).all())
            assert json.loads(lessons[1]) == ["Define a variable", "Explain types"] and lessons[2] is None
            assert c.execute(sa.text("SELECT prerequisites FROM lesson WHERE id = 2")).scalar() == "[1]"
            assert c.execute(sa.text("SELECT prerequisites FROM module WHERE id = 2")).scalar() == "[1]"
            assert c.execute(sa.text("SELECT prerequisites FROM course")).scalar() == '["basic algebra"]'
            assert not sa.inspect(c).has_table("learning_objective")
