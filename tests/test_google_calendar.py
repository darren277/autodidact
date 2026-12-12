"""Per-user Google Calendar: connect flow, encrypted grants, refresh/expiry, sync, Settings.

Google itself is never contacted: the OAuth client and Calendar service are faked.
"""
import time
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from google.auth.exceptions import RefreshError

import lib.apis.google_agenda as ga
import routes.auth as auth
from database import db
from models.user import CalendarEvent, GoogleCredential, User, UserIdentity
from settings import MASTER_ENCRYPTION_KEY


@pytest.fixture
def google(monkeypatch):
    """Google sign-in/OAuth enabled with a fake client registration."""
    monkeypatch.setattr(auth, "GOOGLE_ENABLED", True)
    if "google" not in auth.oauth._registry:
        auth.oauth.register(name="google", client_id="cid", client_secret="secret",
                            authorize_url="https://accounts.google.com/o/oauth2/v2/auth",
                            access_token_url="https://oauth2.googleapis.com/token",
                            client_kwargs={"scope": "openid email profile"})
    return auth.oauth.google


@pytest.fixture
def user(app, client, clean_db):
    client.get("/login/dev")
    with app.app_context():
        return User.query.one().id


def _grant(token=None, **kw):
    base = {"access_token": "ya29.old", "refresh_token": "1//refresh", "expires_at": int(time.time()) + 3600,
            "scope": " ".join(ga.CALENDAR_SCOPES), "userinfo": {"email": "me@gmail.com"}}
    return {**base, **(token or {}), **kw}


class FakeCalendar:
    """Just enough of the Calendar API client for the app's calls."""
    def __init__(self):
        self.inserted, self.updated, self.cal_items = [], [], [
            {"id": "primary@gmail.com", "summary": "Me", "primary": True, "accessRole": "owner"},
            {"id": "holidays", "summary": "Holidays", "accessRole": "reader"}]

    def _exec(self, value):
        return SimpleNamespace(execute=lambda: value)

    def calendarList(self):
        return SimpleNamespace(list=lambda: self._exec({"items": self.cal_items}))

    def calendars(self):
        def insert(body):
            cal = {"id": "autodidact-cal", "summary": body["summary"], "accessRole": "owner"}
            self.cal_items.append(cal)
            return self._exec(cal)
        return SimpleNamespace(insert=insert)

    def events(self):
        def insert(calendarId, body):
            self.inserted.append((calendarId, body))
            return self._exec({"id": f"g{len(self.inserted)}"})
        def update(calendarId, eventId, body):
            self.updated.append((calendarId, eventId, body))
            return self._exec({"id": eventId})
        return SimpleNamespace(insert=insert, update=update)


# --- connect flow -------------------------------------------------------------------

def test_connect_requests_offline_calendar_scopes(client, user, google):
    r = client.get("/connect/google-calendar")
    assert r.status_code == 302
    q = parse_qs(urlparse(r.headers["Location"]).query)
    assert set(q["scope"][0].split()) == {"openid", "email", *ga.CALENDAR_SCOPES}
    assert q["access_type"] == ["offline"] and q["prompt"] == ["consent"]
    assert q["include_granted_scopes"] == ["true"] and q["login_hint"] == ["devuser@example.com"]
    assert q["redirect_uri"] == ["http://localhost/auth/google/callback"]  # same URI as sign-in
    with client.session_transaction() as s:
        assert s["google_oauth_purpose"] == "calendar"


def test_callback_stores_encrypted_grant_and_creates_app_calendar(app, client, user, google, monkeypatch):
    fake = FakeCalendar()
    monkeypatch.setattr(ga, "calendar_service", lambda u: fake)
    monkeypatch.setattr(google, "authorize_access_token", lambda: _grant())
    client.get("/connect/google-calendar")
    r = client.get("/auth/google/callback?code=x&state=y")

    assert r.status_code == 302 and r.headers["Location"] == "/settings"
    with app.app_context():
        u = db.session.get(User, user)
        cred = u.google_credential
        assert cred.google_email == "me@gmail.com"
        assert "1//refresh" not in cred.encrypted_token  # stored encrypted
        assert cred.get_token(MASTER_ENCRYPTION_KEY)["refresh_token"] == "1//refresh"
        assert u.google_calendar_id == "autodidact-cal"
    # Signing in was not affected: still the same dev user, no Google identity added.
    with app.app_context():
        assert UserIdentity.query.filter_by(provider="google").count() == 0
    assert "Google Calendar connected." in client.get("/settings").get_data(as_text=True)


def test_reconnect_without_refresh_token_keeps_the_old_one(app, user):
    with app.app_context():
        u = db.session.get(User, user)
        ga.save_grant(u, _grant())
        ga.save_grant(u, _grant(access_token="ya29.new", refresh_token=None))
        tok = u.google_credential.get_token(MASTER_ENCRYPTION_KEY)
        assert tok["access_token"] == "ya29.new" and tok["refresh_token"] == "1//refresh"


def test_partial_consent_is_flagged(app, client, user, google, monkeypatch):
    monkeypatch.setattr(ga, "calendar_service", lambda u: FakeCalendar())
    monkeypatch.setattr(google, "authorize_access_token", lambda: _grant(scope="openid email " + ga.CALENDAR_SCOPES[0]))
    client.get("/connect/google-calendar")
    client.get("/auth/google/callback?code=x&state=y")
    assert "not every permission was granted" in client.get("/settings").get_data(as_text=True)


def test_denied_consent(client, user, google):
    client.get("/connect/google-calendar")
    r = client.get("/auth/google/callback?error=access_denied&state=y")
    assert r.headers["Location"] == "/settings"
    assert "was not connected" in client.get("/settings").get_data(as_text=True)


# --- credentials --------------------------------------------------------------------

def test_expired_token_is_refreshed_and_saved(app, user, monkeypatch):
    def fake_refresh(self, request):
        self.token = "ya29.refreshed"
        self.expiry = __import__("datetime").datetime.utcnow() + __import__("datetime").timedelta(hours=1)
    monkeypatch.setattr("google.oauth2.credentials.Credentials.refresh", fake_refresh)
    with app.app_context():
        u = db.session.get(User, user)
        ga.save_grant(u, _grant(expires_at=int(time.time()) - 60))
        creds = ga.get_credentials(u)
        assert creds.token == "ya29.refreshed"
        assert u.google_credential.get_token(MASTER_ENCRYPTION_KEY)["access_token"] == "ya29.refreshed"


def test_revoked_grant_is_dropped(app, user, monkeypatch):
    def fail(self, request):
        raise RefreshError("invalid_grant: Token has been expired or revoked.")
    monkeypatch.setattr("google.oauth2.credentials.Credentials.refresh", fail)
    with app.app_context():
        u = db.session.get(User, user)
        ga.save_grant(u, _grant(expires_at=int(time.time()) - 60))
        with pytest.raises(ga.GoogleNotConnected, match="reconnect"):
            ga.get_credentials(u)
        assert GoogleCredential.query.count() == 0


def test_disconnect_revokes_and_forgets(app, client, user, monkeypatch):
    calls = []
    monkeypatch.setattr(ga.requests, "post", lambda url, params, timeout: calls.append((url, params)))
    with app.app_context():
        u = db.session.get(User, user)
        ga.save_grant(u, _grant())
        u.google_calendar_id = "autodidact-cal"
        db.session.commit()
    r = client.post("/disconnect/google-calendar")
    assert r.get_json()["success"]
    assert calls == [(ga.REVOKE_URI, {"token": "1//refresh"})]
    with app.app_context():
        u = db.session.get(User, user)
        assert u.google_credential is None and u.google_calendar_id is None


# --- sync and settings --------------------------------------------------------------

def test_sync_not_connected(client, user):
    r = client.post("/api/calendar/sync/push")
    assert r.status_code == 409 and r.get_json()["reconnect"] is True


def test_sync_push_uses_the_users_own_calendar(app, client, user, monkeypatch):
    from datetime import datetime
    fake = FakeCalendar()
    seen_users = []
    monkeypatch.setattr(ga, "calendar_service", lambda u: seen_users.append(u.id) or fake)
    with app.app_context():
        u = db.session.get(User, user)
        ga.save_grant(u, _grant())
        u.google_calendar_id = "autodidact-cal"
        db.session.add(CalendarEvent(user_id=u.id, title="Study", start_datetime=datetime(2027, 1, 5, 18),
                                     end_datetime=datetime(2027, 1, 5, 19), event_type="study_session"))
        db.session.commit()
    r = client.post("/api/calendar/sync/push")
    assert r.status_code == 200, r.get_json()
    assert seen_users == [user]
    assert [(c, b["summary"]) for c, b in fake.inserted] == [("autodidact-cal", "Study")]
    with app.app_context():
        assert CalendarEvent.query.one().google_event_id == "g1"


def test_calendar_list_only_owned(app, client, user, monkeypatch):
    fake = FakeCalendar()
    monkeypatch.setattr(ga, "calendar_service", lambda u: fake)
    with app.app_context():
        ga.save_grant(db.session.get(User, user), _grant())
    data = client.get("/api/google_calendars").get_json()
    assert data["connected"] and [c["id"] for c in data["calendars"]] == ["primary@gmail.com"]


def test_calendar_list_when_not_connected(client, user):
    r = client.get("/api/google_calendars")
    assert r.status_code == 200 and r.get_json()["connected"] is False


def test_saving_settings_with_blank_key_keeps_the_key(app, client, user):
    """Regression: saving Settings used to wipe the stored OpenAI key."""
    client.post("/settings", json={"openai_api_key": "sk-keep-me"})
    r = client.post("/settings", json={"openai_api_key": "", "google_calendar_id": ""})
    assert r.get_json()["has_api_key"] is True
    with app.app_context():
        assert db.session.get(User, user).get_api_key(MASTER_ENCRYPTION_KEY) == "sk-keep-me"
    assert client.post("/settings", json={"clear_api_key": True}).get_json()["has_api_key"] is False


def test_choosing_a_calendar_requires_connection(client, user):
    r = client.post("/settings", json={"google_calendar_id": "someone-else"})
    assert r.status_code == 400
