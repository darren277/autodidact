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
