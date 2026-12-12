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


def _version():
    with db.engine.connect() as c:
        return c.execute(sa.text("SELECT version_num FROM alembic_version")).scalar()


def test_legacy_database_missing_new_tables_is_adopted(scratch_app):
    from utils.db_migrations import BASELINE_REVISION, upgrade_database
    with scratch_app.app_context():
        db.create_all()  # the pre-migrations way...
        db.session.execute(sa.text("DROP TABLE google_credential; DROP TABLE user_identity"))  # ...from before today
        db.session.execute(sa.text("INSERT INTO course (title) VALUES ('kept')"))
        db.session.commit()

        upgrade_database()

        assert _version() == BASELINE_REVISION
        names = set(sa.inspect(db.engine).get_table_names())
        assert {"google_credential", "user_identity"} <= names
        assert db.session.execute(sa.text("SELECT title FROM course")).scalar() == "kept"


def test_drifted_legacy_database_is_refused(scratch_app):
    from utils.db_migrations import SchemaDriftError, upgrade_database
    with scratch_app.app_context():
        db.create_all()
        db.session.execute(sa.text("ALTER TABLE lesson ADD COLUMN legacy_flag boolean"))
        db.session.commit()
        with pytest.raises(SchemaDriftError, match="legacy_flag"):
            upgrade_database()
        assert "alembic_version" not in sa.inspect(db.engine).get_table_names()
