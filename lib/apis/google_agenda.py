"""Google Calendar access with each user's own OAuth grant.

Replaces the single desktop-app token (google-credentials.json + token.json), which sent
every user's events to one Google account. Users connect Google Calendar from Settings
(routes/auth.py: google_calendar_connect); their tokens are stored encrypted in
GoogleCredential and refreshed here as needed.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

import requests
from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from database import db
from settings import GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, MASTER_ENCRYPTION_KEY

logger = logging.getLogger(__name__)

TOKEN_URI = "https://oauth2.googleapis.com/token"
REVOKE_URI = "https://oauth2.googleapis.com/revoke"

# Narrowest scopes covering what the app does (see docs/SETUP.md):
CALENDAR_SCOPES = [
    "https://www.googleapis.com/auth/calendar.calendarlist.readonly",  # list calendars for Settings
    "https://www.googleapis.com/auth/calendar.app.created",            # create "Autodidact Events" + its events
    "https://www.googleapis.com/auth/calendar.events.owned",           # sync events on calendars the user owns
]
APP_CALENDAR_NAME = "Autodidact Events"


class GoogleNotConnected(Exception):
    """The user has no usable Google grant: never connected, revoked, or expired."""


# --- storing grants ---------------------------------------------------------------

def save_grant(user, token: dict, google_email: str | None = None):
    """Store (or replace) the user's grant from an Authlib token response."""
    from models.user import GoogleCredential
    cred = user.google_credential or GoogleCredential(user_id=user.id)
    previous = cred.get_token(MASTER_ENCRYPTION_KEY) if cred.encrypted_token else {}
    stored = {
        "access_token": token.get("access_token"),
        # Google omits the refresh token on re-consent sometimes; keep the old one then.
        "refresh_token": token.get("refresh_token") or previous.get("refresh_token"),
        "expires_at": token.get("expires_at"),
        "scope": token.get("scope", ""),
    }
    if not stored["refresh_token"]:
        raise GoogleNotConnected("Google didn't grant offline access. Please try connecting again.")
    cred.set_token(stored, MASTER_ENCRYPTION_KEY)
    cred.scopes = stored["scope"]
    cred.google_email = google_email or cred.google_email
    db.session.add(cred)
    db.session.commit()
    return cred


def missing_scopes(user) -> list[str]:
    cred = user.google_credential
    granted = set((cred.scopes or "").split()) if cred else set()
    return [s for s in CALENDAR_SCOPES if s not in granted]


def disconnect(user):
    """Revoke the grant at Google (best effort) and forget it."""
    cred = user.google_credential
    if cred is None:
        return
    try:
        token = cred.get_token(MASTER_ENCRYPTION_KEY)
        requests.post(REVOKE_URI, params={"token": token.get("refresh_token") or token.get("access_token")},
                      timeout=10)
    except Exception as e:
        logger.warning("Google token revocation failed for user %s: %s", user.id, e)
    db.session.delete(cred)
    user.google_calendar_id = None
    db.session.commit()


# --- using grants -----------------------------------------------------------------

def get_credentials(user) -> Credentials:
    """Credentials for this user, refreshed if expired. Raises GoogleNotConnected."""
    cred = user.google_credential
    if cred is None:
        raise GoogleNotConnected("Google Calendar isn't connected. Connect it in Settings.")
    token = cred.get_token(MASTER_ENCRYPTION_KEY)
    expiry = (datetime.fromtimestamp(token["expires_at"], tz=timezone.utc).replace(tzinfo=None)
              if token.get("expires_at") else None)  # google-auth compares naive UTC
    creds = Credentials(
        token=token.get("access_token"), refresh_token=token["refresh_token"], token_uri=TOKEN_URI,
        client_id=GOOGLE_CLIENT_ID, client_secret=GOOGLE_CLIENT_SECRET,
        scopes=(cred.scopes or "").split() or None, expiry=expiry,
    )
    if not creds.valid:
        try:
            creds.refresh(Request())
        except RefreshError as e:
            # Revoked by the user, or expired (7-day limit while the Google Cloud
            # project is in "Testing"). The grant is useless now; drop it.
            logger.info("Google refresh failed for user %s: %s", user.id, e)
            db.session.delete(cred)
            db.session.commit()
            raise GoogleNotConnected("Google Calendar access has expired or was revoked. "
                                     "Please reconnect it in Settings.") from e
        token.update(access_token=creds.token,
                     expires_at=int(creds.expiry.replace(tzinfo=timezone.utc).timestamp()) if creds.expiry else None)
        cred.set_token(token, MASTER_ENCRYPTION_KEY)
        db.session.commit()
    return creds


def calendar_service(user):
    return build("calendar", "v3", credentials=get_credentials(user), cache_discovery=False)


def get_or_create_app_calendar(service, calendar_name: str = APP_CALENDAR_NAME) -> str:
    """ID of the user's calendar named `calendar_name`, creating it if needed."""
    for cal in service.calendarList().list().execute().get("items", []):
        if cal.get("summary") == calendar_name:
            return cal["id"]
    return service.calendars().insert(body={"summary": calendar_name, "timeZone": "UTC"}).execute()["id"]


def list_user_calendars(user) -> list[dict]:
    """The user's calendars that the app can sync with (ones they own)."""
    items = calendar_service(user).calendarList().list().execute().get("items", [])
    return [{"id": c["id"], "summary": c.get("summary", c["id"]), "primary": bool(c.get("primary"))}
            for c in items if c.get("accessRole") == "owner"]
