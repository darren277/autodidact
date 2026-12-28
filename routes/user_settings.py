""""""
from flask import request, jsonify, session, redirect, render_template
from settings import MASTER_ENCRYPTION_KEY


def get_google_calendars_route():
    """The signed-in user's Google calendars, for the Settings dropdown."""
    from lib.apis.google_agenda import GoogleNotConnected, list_user_calendars
    from models.user import User
    user = User.find_by_sub(session['user']['sub'])
    try:
        return jsonify({"success": True, "connected": True, "calendars": list_user_calendars(user)})
    except GoogleNotConnected as e:
        return jsonify({"success": False, "connected": False, "error": str(e), "calendars": []})


def settings_route(db):
    from models.user import User
    user = User.find_by_sub(session['user']['sub'])
    if user is None:
        return redirect('/')

    if request.method == 'POST':
        try:
            data = request.get_json()
            if not data:
                return jsonify({"success": False, "error": "No data provided"}), 400

            # Which Google Calendar to sync with (connecting/disconnecting Google itself is
            # /connect/google-calendar and /disconnect/google-calendar).
            if 'google_calendar_id' in data and data['google_calendar_id']:
                if user.google_credential is None:
                    return jsonify({"success": False, "error": "Connect Google Calendar first."}), 400
                user.google_calendar_id = data['google_calendar_id']

            # OpenAI API key: a new key replaces the old one; a blank field leaves it alone
            # (the field is never pre-filled); `clear_api_key` removes it.
            openai_api_key = (data.get('openai_api_key') or '').strip()
            if data.get('clear_api_key'):
                user.set_api_key(None, MASTER_ENCRYPTION_KEY)
            elif openai_api_key:
                if not openai_api_key.startswith('sk-'):
                    return jsonify({"success": False, "error": "Invalid OpenAI API key format"}), 400
                user.set_api_key(openai_api_key, MASTER_ENCRYPTION_KEY)

            db.session.commit()
            session['user']['has_api_key'] = bool(user.encrypted_api_key)
            session.modified = True
            return jsonify({"success": True, "message": "Settings updated successfully",
                            "has_api_key": bool(user.encrypted_api_key)})

        except Exception as e:
            db.session.rollback()
            return jsonify({"success": False, "error": str(e)}), 500

    from settings import GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET
    session['user']['has_api_key'] = bool(user.encrypted_api_key)
    session.modified = True
    cred = user.google_credential
    display_user = {
        'mode': session['user'].get('mode', 'student'),
        'email': user.email,
        'name': user.name,
        'sub': user.sub,
        'has_api_key': bool(user.encrypted_api_key),
        'google_calendar_id': user.google_calendar_id,
        'google_connected': cred is not None,
        'google_email': cred.google_email if cred else None,
        'google_configured': bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET),
    }
    return render_template('settings.html', user=display_user, active_page='settings')
