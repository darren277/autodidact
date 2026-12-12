"""Sign-in: dev login, the login gate, identity linking, and logout."""
import pytest

from database import db
from models.user import User, UserIdentity


@pytest.fixture(autouse=True)
def _clean(app):
    with app.app_context():
        UserIdentity.query.delete()
        User.query.delete()
        db.session.commit()
    yield


def test_pages_require_sign_in(client):
    r = client.get("/dashboard")
    assert r.status_code == 302 and "/?next=" in r.headers["Location"]


def test_api_returns_401_not_redirect(client):
    r = client.get("/api/lessons")
    assert r.status_code == 401
    assert r.get_json() == {"error": "Sign in required"}


def test_landing_page_shows_enabled_methods(client):
    html = client.get("/").get_data(as_text=True)
    assert "Continue as dev user" in html
    assert "Sign in with Google" not in html  # no Google credentials configured


def test_dev_login_creates_user_and_session(client, app):
    r = client.get("/login/dev?next=/settings")
    assert r.status_code == 302 and r.headers["Location"] == "/settings"
    with client.session_transaction() as s:
        user = s["user"]
    assert user["email"] == "devuser@example.com" and user["mode"] == "student"
    with app.app_context():
        u = User.find_by_sub(user["sub"])
        assert [(i.provider, i.subject) for i in u.identities] == [("dev", "devuser@example.com")]
    assert client.get("/settings").status_code == 200

    # Signing in again reuses the same user.
    client.get("/logout")
    client.get("/login/dev")
    with app.app_context():
        assert User.query.count() == 1


def test_open_redirect_is_blocked(client):
    r = client.get("/login/dev?next=//evil.example/x")
    assert r.headers["Location"] == "/"


def test_logout_clears_session(client):
    client.get("/login/dev")
    client.get("/logout")
    with client.session_transaction() as s:
        assert "user" not in s
    assert client.get("/dashboard").status_code == 302


def test_google_routes_404_when_not_configured(client):
    assert client.get("/login/google").status_code == 404
    assert client.get("/auth/google/callback").status_code == 404


def test_identity_linking_rules(app):
    with app.app_context():
        legacy = User(email="darren@example.com", name="Darren", sub="cognito-sub-123")
        db.session.add(legacy)
        db.session.commit()

        # Verified email from Google links to the existing (Cognito-era) user.
        u = UserIdentity.sign_in("google", "g-1", "darren@example.com", "Darren", email_verified=True)
        assert u.id == legacy.id and u.sub == "cognito-sub-123"

        # Same Google account again: found by identity, no new user.
        assert UserIdentity.sign_in("google", "g-1", "darren@example.com", "Darren").id == legacy.id

        # Unverified email that collides with an existing account is refused.
        with pytest.raises(ValueError):
            UserIdentity.sign_in("other", "x-1", "darren@example.com", "Mallory", email_verified=False)

        # New email: new user with a generated key.
        new = UserIdentity.sign_in("google", "g-2", "new@example.com", "New", email_verified=True)
        assert new.id != legacy.id and len(new.sub) == 32


def test_google_flow_with_mocked_provider(client, app, monkeypatch):
    import routes.auth as auth
    monkeypatch.setattr(auth, "GOOGLE_ENABLED", True)
    if "google" not in auth.oauth._registry:
        auth.oauth.register(
            name="google", client_id="cid", client_secret="secret",
            authorize_url="https://accounts.google.com/o/oauth2/v2/auth",
            access_token_url="https://oauth2.googleapis.com/token",
            client_kwargs={"scope": "openid email profile"},
        )
    r = client.get("/login/google?next=/calendar")
    assert r.status_code == 302
    loc = r.headers["Location"]
    assert loc.startswith("https://accounts.google.com/o/oauth2/v2/auth")
    assert "redirect_uri=http%3A%2F%2Flocalhost%2Fauth%2Fgoogle%2Fcallback" in loc

    monkeypatch.setattr(auth.oauth.google, "authorize_access_token", lambda: {
        "userinfo": {"sub": "google-42", "email": "me@gmail.com", "name": "Me", "email_verified": True}})
    r = client.get("/auth/google/callback?code=abc&state=xyz")
    assert r.status_code == 302 and r.headers["Location"] == "/calendar"
    with app.app_context():
        ident = UserIdentity.query.filter_by(provider="google", subject="google-42").one()
        assert ident.user.email == "me@gmail.com"
