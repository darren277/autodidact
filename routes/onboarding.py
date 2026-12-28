"""Render the current walkthrough and record authenticated progress."""
from dataclasses import asdict

from flask import Blueprint, jsonify, request, session
from flask_login import current_user
from sqlalchemy.dialects.postgresql import insert

from database import db
from lib.edu import tours
from models.user import TourProgress

bp = Blueprint("onboarding", __name__, url_prefix="/api/onboarding")


@bp.app_template_global()
def page_tour():
    identity = session.get("user") or {}
    mode = identity.get("mode")
    if mode not in tours.NAVIGATION or not current_user.is_authenticated:
        return None
    tour = tours.for_page(request.endpoint, mode)
    record = db.session.get(TourProgress, (current_user.id, tour.key))
    status = record.status if record else "new"
    return dict(**asdict(tour), mode=mode, status=status, step=record.step if record else None,
                invite=mode in tours.PAGES.get(request.endpoint, {}) and status == "new")


@bp.post("/progress")
def progress():
    identity = session.get("user") or {}
    mode = identity.get("mode")
    if mode not in tours.NAVIGATION or not current_user.is_authenticated:
        return jsonify(error="Sign in to save tour progress."), 401
    body = request.get_json(silent=True)
    tour = tours.lookup(body.get("key"), mode) if isinstance(body, dict) else None
    if not tour or body.get("step") not in [s.id for s in tour.steps]:
        return jsonify(error="Unknown tour or step. Refresh this page."), 400
    status = body.get("status")
    if status not in ("paused", "skipped", "completed"):
        return jsonify(error="Invalid tour status."), 400
    values = dict(status=status, step=body["step"])
    stmt = insert(TourProgress).values(user_id=current_user.id, tour=tour.key, **values)
    db.session.execute(stmt.on_conflict_do_update(index_elements=["user_id", "tour"], set_=values))
    db.session.commit()
    return jsonify(**values)
