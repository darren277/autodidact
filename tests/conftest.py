"""Test setup.

* Points the app at a separate database (``autodidact_test`` by default, override with
  TEST_POSTGRES_DB) so tests never write into the dev database, and creates its tables.
  Must run before `settings` is imported, which is why it lives here.
* Dev login on, Google off, CSRF off, unless a test overrides them.
"""
import os

os.environ["POSTGRES_DB"] = os.environ.get("TEST_POSTGRES_DB", "autodidact_test")
os.environ.setdefault("ENABLE_DEV_LOGIN", "True")
os.environ["GOOGLE_CLIENT_ID"] = ""
os.environ["GOOGLE_CLIENT_SECRET"] = ""

import pytest  # noqa: E402


@pytest.fixture(scope="session")
def app():
    from manage import create_database
    create_database()

    from main import app as flask_app
    from database import db
    import models.user  # noqa: F401  (register tables)
    import models.lessons  # noqa: F401
    flask_app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
    with flask_app.app_context():
        db.drop_all()
        db.create_all()
    return flask_app


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def clean_db(app):
    """Empty every table (the older script-style tests leave rows behind)."""
    import sqlalchemy as sa
    from database import db
    with app.app_context():
        tables = ", ".join(f'"{t.name}"' for t in db.metadata.sorted_tables)
        db.session.execute(sa.text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
        db.session.commit()
    yield
