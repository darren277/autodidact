"""Sign-in: Flask-Login sessions, Google via OpenID Connect (Authlib), and a dev login.

Replaces the AWS Cognito hosted-UI flow. Sign-in methods:

* Google  -- enabled when GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET are set.
* Dev     -- enabled with ENABLE_DEV_LOGIN=True; signs straight in as a local user.
             For local development only.

Google Calendar access is a separate, opt-in grant ("Connect Google Calendar" in
Settings) requested on top of sign-in, so signing in only ever asks for name and email.
It reuses the same callback URL; `session['google_oauth_purpose']` tells them apart.

Each method maps to a user through `UserIdentity`, so adding another (e.g. email and
password) later is a new provider name, not a schema change.

Compatibility: most routes read the signed-in user from the ``session['user']`` dict
(``sub``, ``email``, ``name``, ``mode``, ``has_api_key``). `_sign_in` keeps that dict in
step with Flask-Login, so those routes work unchanged.
"""
import logging

from authlib.integrations.flask_client import OAuth
from flask import abort, flash, jsonify, redirect, render_template, request, session, url_for
from flask_login import LoginManager, current_user, login_user, logout_user

from database import db
from models.user import User, UserIdentity
from settings import (DEV_LOGIN_EMAIL, DEV_LOGIN_NAME, ENABLE_DEV_LOGIN, GOOGLE_CLIENT_ID,
                      GOOGLE_CLIENT_SECRET)

logger = logging.getLogger(__name__)

login_manager = LoginManager()
oauth = OAuth()

GOOGLE_ENABLED = bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET)

# Endpoints reachable without signing in. Everything else requires a signed-in user.
PUBLIC_ENDPOINTS = {'index', 'login', 'dev_login', 'google_login', 'google_callback', 'logout',
                    'static', 'csrf_token',
                    'mastery.mastery_api'}  # signs in itself: the session, or a MASTERY_API_TOKENS bearer token


@login_manager.user_loader
def _load_user(user_id):
    return db.session.get(User, int(user_id))


def _session_user(user: User, mode: str | None = None) -> dict:
    return {
        'sub': user.sub,
        'email': user.email,
        'name': user.name,
        'mode': mode or session.get('user', {}).get('mode', 'student'),
        'has_api_key': bool(user.encrypted_api_key),
    }


def _sign_in(user: User):
    mode = session.get('user', {}).get('mode')
    login_user(user, remember=True)
    session['user'] = _session_user(user, mode)
    logger.info("Signed in user %s (%s)", user.id, user.email)


def _wants_json() -> bool:
    return (request.path.startswith('/api/') or request.is_json
            or request.accept_mimetypes.best == 'application/json')


def _require_login():
    if request.endpoint in PUBLIC_ENDPOINTS or request.endpoint is None:
        return None
    if current_user.is_authenticated:
        # Restored from the remember-me cookie (or an older session): rebuild the dict.
        if session.get('user', {}).get('sub') != current_user.sub:
            session['user'] = _session_user(current_user)
        return None
    session.pop('user', None)  # stale dict without a Flask-Login session
    if _wants_json():
        return jsonify({"error": "Sign in required"}), 401
    return redirect(url_for('index', next=request.full_path.rstrip('?') if request.method == 'GET' else None))


def init_auth(app):
    login_manager.init_app(app)
    oauth.init_app(app)
    if GOOGLE_ENABLED:
        oauth.register(
            name='google',
            client_id=GOOGLE_CLIENT_ID,
            client_secret=GOOGLE_CLIENT_SECRET,
            server_metadata_url='https://accounts.google.com/.well-known/openid-configuration',
            client_kwargs={'scope': 'openid email profile'},
        )
    if ENABLE_DEV_LOGIN:
        logger.warning("Dev login is ENABLED: anyone who can reach this server can sign in.")

    app.before_request(_require_login)

    @app.context_processor
    def _auth_context():
        return {'google_login_enabled': GOOGLE_ENABLED, 'dev_login_enabled': ENABLE_DEV_LOGIN}

    app.add_url_rule('/login', 'login', login)
    app.add_url_rule('/login/dev', 'dev_login', dev_login)
    app.add_url_rule('/login/google', 'google_login', google_login)
    app.add_url_rule('/auth/google/callback', 'google_callback', google_callback)
    app.add_url_rule('/logout', 'logout', logout)
    app.add_url_rule('/connect/google-calendar', 'google_calendar_connect', google_calendar_connect)
    app.add_url_rule('/disconnect/google-calendar', 'google_calendar_disconnect', google_calendar_disconnect,
                     methods=['POST'])


def _safe_next(target: str | None) -> str:
    # Only allow local paths, to avoid open redirects.
    if target and target.startswith('/') and not target.startswith('//'):
        return target
    return url_for('index')


def login():
    """Pick a sign-in method: straight to Google if it's the only one, else the landing page."""
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    nxt = request.args.get('next')
    if GOOGLE_ENABLED and not ENABLE_DEV_LOGIN:
        return redirect(url_for('google_login', next=nxt))
    return redirect(url_for('index', next=nxt))


def dev_login():
    if not ENABLE_DEV_LOGIN:
        abort(404)
    user = UserIdentity.sign_in('dev', DEV_LOGIN_EMAIL, DEV_LOGIN_EMAIL, DEV_LOGIN_NAME)
    _sign_in(user)
    return redirect(_safe_next(request.args.get('next')))


def google_login():
    if not GOOGLE_ENABLED:
        abort(404)
    session['google_oauth_purpose'] = 'login'
    session['login_next'] = _safe_next(request.args.get('next'))
    return oauth.google.authorize_redirect(url_for('google_callback', _external=True))


def google_callback():
    if not GOOGLE_ENABLED:
        abort(404)
    if session.pop('google_oauth_purpose', 'login') == 'calendar':
        return _google_calendar_callback()
    if request.args.get('error'):
        logger.warning("Google sign-in error: %s", request.args.get('error'))
        flash('Google sign-in was cancelled or failed.', 'error')
        return redirect(url_for('index'))
    try:
        token = oauth.google.authorize_access_token()  # verifies state and the ID token
    except Exception:
        logger.exception("Google token exchange failed")
        flash('Google sign-in failed. Please try again.', 'error')
        return redirect(url_for('index'))

    info = token.get('userinfo') or {}
    try:
        user = UserIdentity.sign_in(
            'google', info['sub'], info.get('email', ''), info.get('name', ''),
            email_verified=bool(info.get('email_verified')),
        )
    except ValueError as e:
        flash(str(e), 'error')
        return redirect(url_for('index'))
    _sign_in(user)
    return redirect(session.pop('login_next', None) or url_for('index'))


def logout():
    # Clear first: logout_user() then marks the remember-me cookie for deletion in the
    # (new) session; clearing afterwards would drop that mark and keep the user signed in.
    session.clear()
    logout_user()
    return redirect(url_for('index'))


# --- Google Calendar grant --------------------------------------------------------

def google_calendar_connect():
    """Ask Google for Calendar access (offline, so sync works without the user present)."""
    if not GOOGLE_ENABLED:
        flash('Google Calendar needs GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET to be configured.', 'error')
        return redirect(url_for('settings'))
    from lib.apis.google_agenda import CALENDAR_SCOPES
    session['google_oauth_purpose'] = 'calendar'
    return oauth.google.authorize_redirect(
        url_for('google_callback', _external=True),
        scope=' '.join(['openid', 'email', *CALENDAR_SCOPES]),
        access_type='offline',          # get a refresh token
        prompt='consent',               # ...every time, so reconnecting always yields one
        include_granted_scopes='true',  # incremental authorization
        login_hint=current_user.email,
    )


def _google_calendar_callback():
    from lib.apis.google_agenda import (GoogleNotConnected, calendar_service, get_or_create_app_calendar,
                                        missing_scopes, save_grant)
    if not current_user.is_authenticated:
        return redirect(url_for('index'))
    if request.args.get('error'):
        flash('Google Calendar was not connected (access was not granted).', 'error')
        return redirect(url_for('settings'))
    try:
        token = oauth.google.authorize_access_token()
        user = current_user._get_current_object()
        save_grant(user, token, google_email=(token.get('userinfo') or {}).get('email'))
        if missing_scopes(user):
            flash('Google Calendar is connected, but not every permission was granted, so some '
                  'sync features may fail. Reconnect and tick all the boxes to fix this.', 'error')
        if not user.google_calendar_id:
            user.google_calendar_id = get_or_create_app_calendar(calendar_service(user))
            db.session.commit()
        flash('Google Calendar connected.', 'success')
    except GoogleNotConnected as e:
        flash(str(e), 'error')
    except Exception:
        logger.exception("Connecting Google Calendar failed")
        db.session.rollback()
        flash('Connecting Google Calendar failed. Please try again.', 'error')
    return redirect(url_for('settings'))


def google_calendar_disconnect():
    from lib.apis.google_agenda import disconnect
    disconnect(current_user._get_current_object())
    return jsonify({"success": True, "message": "Google Calendar disconnected."})
