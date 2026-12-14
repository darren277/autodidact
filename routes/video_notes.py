"""One shared track per lesson/video and a private track per learner."""
import re

from flask import Blueprint, abort, jsonify, request, session
from sqlalchemy import or_

from database import db
from models.lessons import Course, Lesson, Module, VideoNote
from models.user import User
from utils.render import markdown_to_html

bp = Blueprint("video_notes", __name__)


def instructor_for(lesson):
    if lesson.instructor_id is not None:
        return lesson.instructor_id
    return (db.session.query(Course.instructor_id)
            .join(Module, Module.course_id == Course.id)
            .filter(Module.id == lesson.module_id).scalar())


@bp.route("/api/lessons/<int:lesson_id>/video-notes", methods=["GET", "POST", "DELETE"])
def notes(lesson_id):
    sub = session.get("user", {}).get("sub")
    user = (sub and User.find_by_sub(sub)) or abort(401)
    video = request.args.get("video", "")
    if not re.fullmatch(r"[a-f0-9]{64}", video):
        abort(400)
    key = video
    query = Lesson.query.filter_by(id=lesson_id)
    if request.method != "GET":
        # Serialize the overlap check and write, including the first note on an empty track.
        query = query.with_for_update()
    lesson = query.first_or_404()
    instructor = instructor_for(lesson) == user.id
    visible = VideoNote.query.filter_by(lesson_id=lesson_id, video_key=key).filter(
        or_(VideoNote.shared.is_(True), VideoNote.author_id == user.id))

    if request.method != "GET":
        data = request.get_json()
        if not isinstance(data, dict):
            abort(400)
        note = None
        if "id" in data or request.method == "DELETE":
            if type(data.get("id")) is not int:
                abort(400)
            note = visible.filter_by(id=data["id"]).first_or_404()
            if note.shared and not instructor:
                abort(403)
        if request.method == "DELETE":
            db.session.delete(note)
        else:
            shared = data.get("shared", False)
            if type(shared) is not bool or (note and note.shared != shared):
                abort(400)
            if shared and not instructor:
                abort(403)
            start, end, body = (data.get(k) for k in ("start", "end", "body"))
            if (type(start) is not int or type(end) is not int or not 0 <= start < end <= 2147483647
                    or not isinstance(body, str) or not 0 < len(body.strip()) <= 10000):
                return jsonify(error="Enter a note and a valid time range."), 400
            conflicts = visible.filter_by(shared=shared).filter(
                VideoNote.start_ms < end, VideoNote.end_ms > start)
            if note:
                conflicts = conflicts.filter(VideoNote.id != note.id)
            if conflicts.first():
                return jsonify(error="This range overlaps another note on this track."), 409
            if not note:
                note = VideoNote(lesson_id=lesson_id, video_key=key, shared=shared)
                db.session.add(note)
            note.author_id = user.id
            note.start_ms, note.end_ms, note.body = start, end, body.strip()
        db.session.commit()

    return jsonify(instructor=instructor, notes=[
        dict(id=n.id, shared=n.shared, start=n.start_ms, end=n.end_ms,
             html=markdown_to_html(n.body), body=n.body if instructor or not n.shared else None)
        for n in visible.order_by(VideoNote.start_ms, VideoNote.id)
    ])
