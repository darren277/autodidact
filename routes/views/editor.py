"""HTML authoring routes. Validate the entire submission before committing."""
import json

from flask import flash, redirect, render_template, request, url_for
from sqlalchemy.exc import SQLAlchemyError

from database import db
from lib.edu.editor import editor_fields, selections
from lib.edu.graph import set_prerequisites
from models.lessons import Course, Lesson, Module
from routes.views.editor_files import apply_files

MODELS = {"course": Course, "module": Module, "lesson": Lesson}
LIST_FIELDS = {"course": ("objectives", "requirements"), "module": ("learning_outcomes",)}


def _page(kind, record):
    model = MODELS[kind]
    others = model.query.filter(model.id != record.id).order_by(model.title, model.id).all()
    context = {kind: record, "other_" + kind + "s": others}
    if kind == "module":
        context["courses"] = Course.query.order_by(Course.title).all()
        context["available_lessons"] = Lesson.query.filter_by(module_id=None).order_by(Lesson.title).all()
    if kind == "lesson":
        context["modules"] = Module.query.order_by(Module.course_id, Module.order, Module.id).all()
    return render_template(f"{kind}s/edit.html", **context)


def _selected(model, key, exclude=None):
    ids = selections(request.form.getlist(key + "[]"))
    rows = model.query.filter(model.id.in_(ids)).all() if ids else []
    if len(rows) != len(ids) or exclude in rows:
        raise ValueError("Invalid selection. Check the selected records.")
    return rows


def _apply(kind, record):
    form = request.form
    fields = editor_fields(kind, form)
    for parent in ("module", "course"):
        key = parent + "_id"
        if key in fields and db.session.get(MODELS[parent], fields[key]) is None:
            raise ValueError(f"Select an existing {parent}.")
    for key in LIST_FIELDS.get(kind, ()):
        fields[key] = json.dumps([v.strip() for v in form.getlist(key + "[]") if v.strip()])
    if kind != "course":
        key = "related_" + kind + "s"
        fields[key] = json.dumps([r.id for r in _selected(type(record), key, record)])
    key = "prerequisite_courses" if kind == "course" else "prerequisites"
    prerequisites = _selected(type(record), key, record)
    if kind == "module":
        for lesson in _selected(Lesson, "add_lessons"):
            if lesson.module_id is not None:
                raise ValueError("This lesson already belongs to a module. Move it in the lesson editor.")
            record.lessons.append(lesson)
        for lesson in _selected(Lesson, "remove_lessons"):
            if lesson not in record.lessons:
                raise ValueError("That lesson does not belong to this module.")
            record.lessons.remove(lesson)
    for name, value in fields.items():
        setattr(record, name, value)
    set_prerequisites(record, prerequisites)
    db.session.add(record)
    db.session.flush()
    if kind != "course":
        apply_files(kind, record)


def _redisplay(kind, record):
    """Repopulate an invalid form without flushing any submitted edits."""
    form = request.form
    for name in ("title", "description", "overview", "content", "examples", "exercises",
                 "resources", "assessment", "code", "term", "subject_code", "rationale", "difficulty"):
        if name in form and hasattr(type(record), name):
            setattr(record, name, form[name])
    for name in LIST_FIELDS.get(kind, ()):
        setattr(record, name, json.dumps(form.getlist(name + "[]")))
    if kind == "course":
        record.credits = form.get("credits", type=float)
        record.estimated_hours = form.get("estimated_hours", type=int)
    else:
        parent = "course_id" if kind == "module" else "module_id"
        setattr(record, parent, form.get(parent, type=int))
        record.order = form.get(kind + "_order", type=int)
        tags = [tag.strip() for tag in form.get("tags", "").split(",")]
        record.tags = json.dumps(tags) if kind == "lesson" else tags
        related = "related_" + kind + "s"
        setattr(record, related, json.dumps(form.getlist(related + "[]", type=int)))
        if kind == "lesson":
            record.estimated_time_hours = form.get("estimated_hours", type=int)
            record.estimated_time_minutes = form.get("estimated_minutes", type=int)
    key = "prerequisite_courses" if kind == "course" else "prerequisites"
    picked = form.getlist(key + "[]", type=int)
    model = type(record)
    record.prerequisites = model.query.filter(model.id.in_(picked)).all()
    return _page(kind, record)


def edit_record(kind, record_id=None):
    if kind == "lesson":
        from routes.curricula import _require_teacher
        _require_teacher()
    model = MODELS[kind]
    record = db.get_or_404(model, record_id) if record_id is not None else model()
    if request.method == "GET":
        if record_id is None and kind != "course":
            parent = "course_id" if kind == "module" else "module_id"
            setattr(record, parent, request.args.get(parent, type=int))
        return _page(kind, record)
    try:
        with db.session.no_autoflush:
            _apply(kind, record)
        db.session.commit()
    except (ValueError, SQLAlchemyError) as exc:
        db.session.rollback()
        flash(str(exc) if isinstance(exc, ValueError) else "Could not save. Check your entries and retry.", "error")
        if request.files and any(request.files.values()):
            flash("Please select your uploads again.", "warning")
        # Render a fresh form after rollback, retaining the submitted text.
        if record_id is None:
            record = model()
        with db.session.no_autoflush:
            page = _redisplay(kind, record)
        db.session.rollback()
        return page, 400
    flash(f"{kind.title()} saved.", "success")
    if kind == "lesson":
        return redirect(url_for("edit_lesson", lesson_id=record.id))
    return redirect(url_for("list_" + kind + "s"))
