"""Bring the database schema up to date with the Alembic migrations in migrations/.

Databases created before migrations were introduced (by `manage.py create_tables`, i.e.
db.create_all()) have the tables but no alembic_version. For those, `upgrade_database`
first creates any baseline tables they lack (create_all only ever added tables), checks
that the database then matches the baseline schema exactly, and only then stamps it at the
baseline revision; later migrations then run as usual. If anything else differs, it stops
rather than guess.

"The baseline schema" is taken from migration 0001 itself (not the current models, which
move on with every later migration): its upgrade() is replayed against a recorder.

Run inside an app context with Flask-Migrate initialised.
"""
import importlib.util
import os
from contextlib import contextmanager

import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from flask_migrate import stamp, upgrade

from database import db

BASELINE_REVISION = "0001"
# Postgres advisory lock id: serialises concurrent upgrades (e.g. several k8s init containers).
_MIGRATION_LOCK_ID = 0x41555444  # "AUTD"


_BASELINE_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "migrations", "versions", "0001_baseline_schema.py")


class SchemaDriftError(RuntimeError):
    pass


class _RecordingOp:
    """Stands in for alembic.op while replaying the baseline migration into a MetaData."""

    def __init__(self, metadata):
        self.metadata = metadata

    @staticmethod
    def f(name):
        return name

    def create_table(self, name, *items, **kw):
        return sa.Table(name, self.metadata, *items, **kw)

    @contextmanager
    def batch_alter_table(self, name, schema=None):
        table = self.metadata.tables[name]

        class _Batch:
            @staticmethod
            def f(n):
                return n

            @staticmethod
            def create_index(index_name, columns, unique=False, **kw):
                sa.Index(index_name, *[table.c[c] for c in columns], unique=unique)

        yield _Batch()


def baseline_metadata() -> sa.MetaData:
    """The schema as of the baseline revision, rebuilt from migration 0001."""
    spec = importlib.util.spec_from_file_location("_baseline_migration", _BASELINE_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    metadata = sa.MetaData()
    module.op = _RecordingOp(metadata)
    module.upgrade()
    return metadata


def adopt_legacy_database() -> bool:
    """Stamp a pre-migrations database at the baseline. Returns True if it did."""
    baseline = baseline_metadata()
    tables = set(sa.inspect(db.engine).get_table_names())
    if "alembic_version" in tables or not tables & set(baseline.tables):
        return False  # already managed, or empty (upgrade will create everything)

    baseline.create_all(db.engine)  # baseline tables this older database lacks (checkfirst)
    with db.engine.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn), baseline)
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
