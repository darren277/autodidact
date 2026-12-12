"""
Database configuration and initialization
"""
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import MetaData

# Constraint names follow PostgreSQL's own defaults (e.g. user_email_key, lesson_module_id_fkey),
# which is what the tables created before migrations were introduced already use. Explicit
# names in models (e.g. _user_lesson_chat_uc) still win. Named constraints let Alembic
# migrations alter or drop them later.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "%(table_name)s_%(column_0_N_name)s_key",
    "ck": "%(table_name)s_%(constraint_name)s_check",
    "fk": "%(table_name)s_%(column_0_N_name)s_fkey",
    "pk": "%(table_name)s_pkey",
}

# Create the SQLAlchemy instance
db = SQLAlchemy(metadata=MetaData(naming_convention=NAMING_CONVENTION))
