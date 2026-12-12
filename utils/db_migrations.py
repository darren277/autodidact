"""Bring the database schema up to date with the Alembic migrations in migrations/.

Databases created before migrations were introduced (by `manage.py create_tables`, i.e.
db.create_all()) have the tables but no alembic_version. For those, `upgrade_database`
first creates any tables added since (create_all only ever added tables), checks that the
database then matches the models exactly, and only then stamps it as the baseline revision.
If anything else differs, it stops rather than guess.

Run inside an app context with Flask-Migrate initialised.
"""
import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from flask_migrate import stamp, upgrade

from database import db

BASELINE_REVISION = "0001"
# Postgres advisory lock id: serialises concurrent upgrades (e.g. several k8s init containers).
_MIGRATION_LOCK_ID = 0x41555444  # "AUTD"


class SchemaDriftError(RuntimeError):
    pass


def adopt_legacy_database() -> bool:
    """Stamp a pre-migrations database at the baseline. Returns True if it did."""
    tables = set(sa.inspect(db.engine).get_table_names())
    if "alembic_version" in tables or not tables & set(db.metadata.tables):
        return False  # already managed, or empty (upgrade will create everything)

    db.create_all()  # tables added after this database was created
    with db.engine.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn), db.metadata)
    if diffs:
        listing = "\n".join(f"  {d}" for d in diffs)
        raise SchemaDriftError(
            "This database predates migrations and doesn't match the baseline schema, so it "
            f"can't be adopted automatically. Differences:\n{listing}\n"
            "Fix these by hand (or recreate the database), then run this again.")
    stamp(revision=BASELINE_REVISION)
    return True


def upgrade_database():
    # Held on its own connection for the whole run; a second process waits here, then finds
    # the work already done.
    with db.engine.connect() as lock:
        lock.execute(sa.text("SELECT pg_advisory_lock(:id)"), {"id": _MIGRATION_LOCK_ID})
        try:
            if adopt_legacy_database():
                print(f"Existing database adopted: stamped at baseline revision {BASELINE_REVISION}.")
            upgrade()
        finally:
            lock.execute(sa.text("SELECT pg_advisory_unlock(:id)"), {"id": _MIGRATION_LOCK_ID})
