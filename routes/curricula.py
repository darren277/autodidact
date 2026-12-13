"""Curricula and learning objectives: pages for learners and teachers.

    GET  /curricula                                list (published ones, plus your own drafts)
    GET  /curricula/new, POST /curricula/new       create (teacher)
    GET  /curricula/<id>                           curriculum: learn next, prerequisite graph, courses
    GET  /curricula/<id>/edit, POST ...            title, description, published, courses and order (teacher)
    POST /curricula/<id>/delete                    delete (teacher; courses are kept)
    GET  /export_curriculum/<id>.json              the curriculum as a bundle (docs/CURRICULA.md)

    GET  /lessons/<id>/objectives                  the objective editor (teacher)
    POST /lessons/<id>/objectives                  add one
    POST /objectives/<id>                          save one
    POST /objectives/<id>/delete | /move           delete, or move up/down (form: direction)
    POST /lessons/<id>/objectives/suggest          suggestions at a Bloom's level (teacher's OpenAI key)

"Teacher" is the session's mode toggle, as in the rest of the app. A curriculum's owner (its
creator, or whoever imported it with --owner) and, for unowned ones, any teacher can edit it.
"""
from __future__ import annotations

import json

from flask import Blueprint, Response, abort, flash, redirect, render_template, request, session, url_for

from database import db
from lib.edu.graph import PrerequisiteCycleError, set_prerequisites
from lib.edu.taxonomy import ACTION_VERBS, BLOOMS_LEVELS, normalize_blooms_level
from models.curriculum import Curriculum, LearningObjective
from models.lessons import Course, Lesson
from models.user import User

bp = Blueprint('curricula', __name__)


def _user() -> User:
    return User.find_by_sub(session['user']['sub'])


def _is_teacher() -> bool:
    return session.get('user', {}).get('mode') == 'teacher'


def _require_teacher():
    if not _is_teacher():
        abort(403)


def can_view(cur: Curriculum, user: User) -> bool:
    return cur.published or cur.owner_id in (None, user.id)


def can_edit(cur: Curriculum, user: User) -> bool:
    return _is_teacher() and cur.owner_id in (None, user.id)


def _curriculum(curriculum_id, *, edit=False) -> tuple[Curriculum, User]:
    cur = db.session.get(Curriculum, curriculum_id) or abort(404)
    user = _user()
    if not can_view(cur, user) or (edit and not can_edit(cur, user)):
        abort(404 if not can_view(cur, user) else 403)
    return cur, user


# --- curricula ----------------------------------------------------------------------------

@bp.get('/curricula')
def index():
    from lib.edu.progress import progress_for
    user = _user()
    curricula = [c for c in Curriculum.query.order_by(Curriculum.title).all() if can_view(c, user)]
    rows = []
    for cur in curricula:
        p = progress_for(user, cur.courses)
        done = sum(p.course_counts(c)[0] for c in cur.courses)
        total = sum(p.course_counts(c)[1] for c in cur.courses)
        rows.append({'curriculum': cur, 'done': done, 'total': total, 'next': p.learnable[:1]})
    return render_template('curricula/index.html', active_page='curricula', rows=rows,
                           teacher=_is_teacher())


@bp.get('/curricula/<int:curriculum_id>')
def view(curriculum_id):
    from lib.edu.layout import graph_view
    from lib.edu.progress import progress_for
    cur, user = _curriculum(curriculum_id)
    courses = cur.courses
    p = progress_for(user, courses)
    graph = graph_view(courses, href=lambda c: url_for('view_course', course_id=c.id),
                       state=p.course_state, label=lambda c: f"{c.code} · {c.title}" if c.code else c.title,
                       done=lambda c: c.id in p.done_courses)
    return render_template('curricula/view.html', active_page='curricula', curriculum=cur, courses=courses,
                           progress=p, graph=graph, can_edit=can_edit(cur, user))


def _apply_form(cur: Curriculum):
    """Title, description, published and the ordered course list from the edit form."""
    title = (request.form.get('title') or '').strip()
    if not title:
        raise ValueError('A curriculum needs a title.')
    cur.title = title[:200]
    cur.description = (request.form.get('description') or '').strip() or None
    cur.published = request.form.get('published') == 'on'
    picked = []
    for cid in request.form.getlist('courses[]'):
        course = db.session.get(Course, int(cid)) if cid.isdigit() else None
        if course is None:
            continue
        pos = request.form.get(f'position_{course.id}', '')
        picked.append((int(pos) if pos.lstrip('-').isdigit() else 10 ** 6, course.title.lower(), course))
    wanted = [c for *_, c in sorted(picked, key=lambda t: t[:2])]
    if [c.id for c in cur.courses] != [c.id for c in wanted]:
        cur.course_links = []
        db.session.flush()
        cur.set_courses(wanted)


def _edit_page(cur, status=200):
    courses = Course.query.order_by(Course.code, Course.title).all()
    position = {c.id: i for i, c in enumerate(cur.courses, 1)} if cur.id else {}
    courses.sort(key=lambda c: (position.get(c.id, 10 ** 6), (c.title or '').lower()))
    return render_template('curricula/edit.html', active_page='curricula', curriculum=cur, courses=courses,
                           position=position), status


@bp.route('/curricula/new', methods=['GET', 'POST'])
def create():
    _require_teacher()
    cur = Curriculum(title='')
    if request.method == 'GET':
        return _edit_page(cur)
    cur.owner_id = _user().id
    db.session.add(cur)
    try:
        _apply_form(cur)
    except ValueError as e:
        db.session.rollback()
        flash(str(e), 'error')
        return _edit_page(Curriculum(title=request.form.get('title', '')), 400)
    db.session.commit()
    flash('Curriculum created.', 'success')
    return redirect(url_for('curricula.view', curriculum_id=cur.id))


@bp.route('/curricula/<int:curriculum_id>/edit', methods=['GET', 'POST'])
def edit(curriculum_id):
    cur, _ = _curriculum(curriculum_id, edit=True)
    if request.method == 'GET':
        return _edit_page(cur)
    try:
        _apply_form(cur)
    except ValueError as e:
        db.session.rollback()
        flash(str(e), 'error')
        return _edit_page(cur, 400)
    db.session.commit()
    flash('Curriculum saved.', 'success')
    return redirect(url_for('curricula.view', curriculum_id=cur.id))


@bp.post('/curricula/<int:curriculum_id>/delete')
def delete(curriculum_id):
    cur, _ = _curriculum(curriculum_id, edit=True)
    db.session.delete(cur)
    db.session.commit()
    flash(f'Deleted the curriculum “{cur.title}” (its courses are still here).', 'success')
    return redirect(url_for('curricula.index'))


@bp.get('/export_curriculum/<int:curriculum_id>.json')
def export(curriculum_id):
    import re
    from lib.edu.bundle import export_bundle
    cur, _ = _curriculum(curriculum_id)
    body = json.dumps(export_bundle(curriculum=cur, instance=request.host_url.rstrip('/')), indent=2,
                      ensure_ascii=False)
    name = re.sub(r'[^A-Za-z0-9_-]+', '_', cur.title).strip('_') or 'curriculum'
    return Response(body, mimetype='application/json',
                    headers={'Content-Disposition': f'attachment; filename="{name}.json"'})


# --- learning objectives ------------------------------------------------------------------

def _objective_form(obj: LearningObjective, candidates):
    """Fields from the form into `obj`. Raises ValueError with a message for the teacher."""
    statement = ' '.join((request.form.get('statement') or '').split())
    if not statement:
        raise ValueError('An objective needs a statement.')
    obj.statement = statement
    obj.blooms_level = normalize_blooms_level(request.form.get('blooms_level'))
    obj.code = (request.form.get('code') or '').strip()[:50] or None
    obj.acceptance_criteria = (request.form.get('acceptance_criteria') or '').strip() or None
    minutes = (request.form.get('estimated_minutes') or '').strip()
    if minutes and not minutes.isdigit():
        raise ValueError('Minutes must be a whole number.')
    obj.estimated_minutes = int(minutes) if minutes else None
    if 'prerequisites_present' in request.form:
        ids = {int(i) for i in request.form.getlist('prerequisites[]') if i.isdigit()}
        try:
            set_prerequisites(obj, [o for o in candidates if o.id in ids and o is not obj])
        except PrerequisiteCycleError:
            raise ValueError('Those prerequisites would make a circle (something would end up requiring itself).')


def _course_objectives(lesson):
    """Every objective in the lesson's course (the choices for prerequisites), in course order."""
    from lib.edu.progress import ordered_lessons
    course = lesson.module.course if lesson.module and lesson.module.course else None
    lessons = list(ordered_lessons(course)) if course else [lesson]
    return [o for l in lessons for o in l.objectives]


def _objectives_page(lesson, suggestions=None, level=None, status=200):
    return render_template('curricula/objectives.html', active_page='curricula', lesson=lesson,
                           objectives=lesson.objectives, candidates=_course_objectives(lesson),
                           levels=BLOOMS_LEVELS, verbs=ACTION_VERBS, suggestions=suggestions or [],
                           suggest_level=level), status


def _lesson(lesson_id) -> Lesson:
    _require_teacher()
    return db.session.get(Lesson, lesson_id) or abort(404)


@bp.get('/lessons/<int:lesson_id>/objectives')
def objectives(lesson_id):
    return _objectives_page(_lesson(lesson_id))


@bp.post('/lessons/<int:lesson_id>/objectives')
def add_objective(lesson_id):
    lesson = _lesson(lesson_id)
    obj = LearningObjective(lesson=lesson, order=max((o.order or 0 for o in lesson.objectives), default=0) + 1)
    try:
        _objective_form(obj, _course_objectives(lesson))
    except ValueError as e:
        db.session.rollback()
        flash(str(e), 'error')
        return _objectives_page(db.session.get(Lesson, lesson_id), status=400)
    db.session.add(obj)
    db.session.commit()
    flash('Objective added.', 'success')
    return redirect(url_for('curricula.objectives', lesson_id=lesson_id) + f'#objective-{obj.id}')


def _objective(objective_id) -> LearningObjective:
    _require_teacher()
    return db.session.get(LearningObjective, objective_id) or abort(404)


@bp.post('/objectives/<int:objective_id>')
def save_objective(objective_id):
    obj = _objective(objective_id)
    lesson_id = obj.lesson_id
    try:
        _objective_form(obj, _course_objectives(obj.lesson))
    except ValueError as e:
        db.session.rollback()
        flash(str(e), 'error')
        return redirect(url_for('curricula.objectives', lesson_id=lesson_id) + f'#objective-{objective_id}')
    db.session.commit()
    flash('Objective saved.', 'success')
    return redirect(url_for('curricula.objectives', lesson_id=lesson_id) + f'#objective-{objective_id}')


@bp.post('/objectives/<int:objective_id>/delete')
def delete_objective(objective_id):
    obj = _objective(objective_id)
    lesson_id = obj.lesson_id
    obj.lesson.objectives.remove(obj)
    db.session.delete(obj)
    db.session.commit()
    flash('Objective deleted.', 'success')
    return redirect(url_for('curricula.objectives', lesson_id=lesson_id))


@bp.post('/objectives/<int:objective_id>/move')
def move_objective(objective_id):
    obj = _objective(objective_id)
    siblings = list(obj.lesson.objectives)
    i = siblings.index(obj)
    j = i - 1 if request.form.get('direction') == 'up' else i + 1
    if 0 <= j < len(siblings):
        siblings[i], siblings[j] = siblings[j], siblings[i]
        for n, o in enumerate(siblings, 1):
            o.order = n
        db.session.commit()
    return redirect(url_for('curricula.objectives', lesson_id=obj.lesson_id) + f'#objective-{obj.id}')


@bp.post('/lessons/<int:lesson_id>/objectives/suggest')
def suggest(lesson_id):
    from lib.edu.suggest import suggest_objectives
    from lib.quiz.generate import GenerationError
    from settings import ASSISTANT_REASONING_EFFORT, GPT_MODEL_ID
    from utils.api_key_manager import get_user_api_key
    lesson = _lesson(lesson_id)
    level = request.form.get('blooms_level') or ''
    try:
        level = normalize_blooms_level(level)
        if level is None:
            raise GenerationError("Pick a Bloom's level first.")
        key = get_user_api_key(_user().sub)
        if not key:
            raise GenerationError('Add your OpenAI API key in Settings to get suggestions.')
        found = suggest_objectives(lesson, level, request.form.get('count', 3, type=int) or 3, api_key=key,
                                   model=GPT_MODEL_ID, reasoning_effort=ASSISTANT_REASONING_EFFORT,
                                   avoid=[o.statement for o in lesson.objectives])
    except (GenerationError, ValueError) as e:
        flash(str(e) if str(e) else "Pick a Bloom's level first.", 'error')
        return _objectives_page(lesson, level=level if level in BLOOMS_LEVELS else None, status=400)
    return _objectives_page(lesson, suggestions=found, level=level)
