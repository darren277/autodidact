"""GET /api/mastery: the signed-in user's mastery by subject code, learning objective and course (lib.edu.mastery).

Other programs (e.g. a learning-ROI scorer) can read it without a session by sending a token:

    Authorization: Bearer <token>       tokens from MASTERY_API_TOKENS: "token1:alice@example.com,token2:bob@..."

Each token reads only the mastery of the user it is mapped to. Unset (the default): session only.
"""
from __future__ import annotations

import hmac

from flask import Blueprint, jsonify, request
from flask_login import current_user

from settings import MASTERY_API_TOKENS

bp = Blueprint('mastery', __name__)


def _token_users() -> dict:
    out = {}
    for pair in (MASTERY_API_TOKENS or '').split(','):
        token, _, email = pair.strip().partition(':')
        if token.strip() and email.strip():
            out[token.strip()] = email.strip().lower()
    return out


def _token_user():
    from models.user import User
    auth = request.headers.get('Authorization', '')
    if not auth.lower().startswith('bearer '):
        return None
    given = auth[7:].strip()
    for token, email in _token_users().items():
        if hmac.compare_digest(given.encode(), token.encode()):
            return User.query.filter(User.email.ilike(email)).first()
    return None


@bp.get('/api/mastery')
def mastery_api():
    from lib.edu.mastery import mastery
    user = current_user if current_user.is_authenticated else _token_user()
    if user is None:
        return jsonify({'error': 'Sign in, or send a valid MASTERY_API_TOKENS bearer token'}), 401
    return jsonify({'user': user.email, **mastery(user)})
