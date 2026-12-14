"""Teacher-only suggestions and configuration for authoring requests."""
from flask import Blueprint, jsonify, request, session

from database import db
from lib.generation.client import GenerationError
from lib.generation.course import draft_course
from lib.generation.curriculum import draft_curriculum
from lib.generation.lesson import draft_lesson
from lib.generation.module import draft_module
from lib.generation.objective import draft_objective
from models.lessons import Course, Lesson, Module
from models.user import User
from settings import ASSISTANT_REASONING_EFFORT, GPT_MODEL_ID


bp = Blueprint("generation", __name__, url_prefix="/api/generation")


def generation_options(user) -> dict:
    from utils.api_key_manager import get_user_api_key

    key = get_user_api_key(user.sub)
    if not key or not key.strip():
        raise GenerationError("Add your OpenAI API key in Settings to generate content.")
    return {"api_key": key, "model": GPT_MODEL_ID, "reasoning_effort": ASSISTANT_REASONING_EFFORT}


@bp.post("/course")
def course():
    identity = session.get("user", {})
    if identity.get("mode") != "teacher":
        return jsonify(error="Switch to teacher mode to draft courses."), 403
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify(error="Expected a course form."), 400
    user = User.find_by_sub(identity["sub"])
    modules, curricula = [], []
    course_id = body.get("course_id")
    if course_id is not None:
        if type(course_id) is not int or not 1 <= course_id <= 2147483647:
            return jsonify(error="Invalid course."), 400
        record = db.session.get(Course, course_id)
        if record is None:
            return jsonify(error="Course not found."), 404
        modules = [m.title for m in sorted(record.modules, key=lambda m: (m.order or 0, m.id))[:40]]
        curricula = [link.curriculum.title for link in record.curriculum_links
                     if link.curriculum.published or link.curriculum.owner_id in (None, user.id)][:10]
    try:
        suggestions = draft_course(body.get("fields"), body.get("values"), body.get("instructions", ""),
                                   modules=modules, curricula=curricula, **generation_options(user))
    except GenerationError as exc:
        return jsonify(error=str(exc)), 400
    return jsonify(suggestions=suggestions)


@bp.post("/module")
def module():
    identity = session.get("user", {})
    if identity.get("mode") != "teacher":
        return jsonify(error="Switch to teacher mode to draft modules."), 403
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify(error="Expected a module form."), 400
    course_id = body.get("course_id")
    if type(course_id) is not int or not 1 <= course_id <= 2147483647:
        return jsonify(error="Select a course first."), 400
    parent = db.session.get(Course, course_id)
    if parent is None:
        return jsonify(error="Course not found."), 404
    module_id = body.get("module_id")
    if module_id is not None:
        if type(module_id) is not int or not 1 <= module_id <= 2147483647:
            return jsonify(error="Invalid module."), 400
        if db.session.get(Module, module_id) is None:
            return jsonify(error="Module not found."), 404
    user = User.find_by_sub(identity["sub"])
    try:
        suggestions = draft_module(body.get("fields"), body.get("values"), body.get("instructions", ""),
                                   course=parent, module_id=module_id, **generation_options(user))
    except GenerationError as exc:
        return jsonify(error=str(exc)), 400
    return jsonify(suggestions=suggestions)


@bp.post("/lesson")
def lesson():
    identity = session.get("user", {})
    if identity.get("mode") != "teacher":
        return jsonify(error="Switch to teacher mode to draft lessons."), 403
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify(error="Expected a lesson form."), 400
    module_id = body.get("module_id")
    if type(module_id) is not int or not 1 <= module_id <= 2147483647:
        return jsonify(error="Select a module first."), 400
    parent = db.session.get(Module, module_id)
    if parent is None:
        return jsonify(error="Module not found."), 404
    record = None
    lesson_id = body.get("lesson_id")
    if lesson_id is not None:
        if type(lesson_id) is not int or not 1 <= lesson_id <= 2147483647:
            return jsonify(error="Invalid lesson."), 400
        record = db.session.get(Lesson, lesson_id)
        if record is None:
            return jsonify(error="Lesson not found."), 404
    user = User.find_by_sub(identity["sub"])
    try:
        suggestions = draft_lesson(body.get("fields"), body.get("values"), body.get("instructions", ""),
                                   module=parent, lesson=record, **generation_options(user))
    except GenerationError as exc:
        return jsonify(error=str(exc)), 400
    return jsonify(suggestions=suggestions)


@bp.post("/lessons/<int:lesson_id>/objective")
def objective(lesson_id):
    identity = session.get("user", {})
    if identity.get("mode") != "teacher":
        return jsonify(error="Switch to teacher mode to draft objectives."), 403
    lesson = db.get_or_404(Lesson, lesson_id)
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify(error="Expected an objective form."), 400
    current = None
    ident = body.get("objective_id")
    if ident is not None:
        current = next((o for o in lesson.objectives if type(ident) is int and o.id == ident), None)
        if current is None:
            return jsonify(error="Objective not found in this lesson."), 404
    try:
        result = draft_objective(lesson, current, body.get("fields"), body.get("values"),
                                 body.get("instructions", ""), **generation_options(User.find_by_sub(identity["sub"])))
    except GenerationError as exc:
        return jsonify(error=str(exc)), 400
    return jsonify(suggestions=result)


@bp.post("/curriculum")
def curriculum():
    from sqlalchemy.orm import selectinload
    from routes.curricula import _curriculum, _is_teacher, _user

    if not _is_teacher():
        return jsonify(error="Switch to teacher mode to plan a curriculum."), 403
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or body.get("action", "draft") not in ("draft", "sequence"):
        return jsonify(error="Expected a curriculum form."), 400
    key = body.get("curriculum_id")
    if key is not None:
        if type(key) is not int or not 1 <= key <= 2147483647:
            return jsonify(error="Invalid curriculum."), 400
        _, user = _curriculum(key, edit=True)
    else:
        user = _user()
    try:
        options = {} if body.get("action") == "sequence" else generation_options(user)
        catalog = Course.query.options(selectinload(Course.prerequisites)).order_by(Course.id).all()
        suggestions = draft_curriculum(body, catalog, **options)
    except GenerationError as exc:
        return jsonify(error=str(exc)), 400
    return jsonify(suggestions=suggestions)
