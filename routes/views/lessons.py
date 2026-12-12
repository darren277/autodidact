""""""
from flask import render_template, session, jsonify

class LessonView:
    """A Lesson plus the display fields lessons/view.html expects.

    Wraps the model (so template calls like lesson.get_tags() keep working) and adds
    rendered HTML for the Markdown fields, the module title, and related lessons.
    """

    def __init__(self, lesson):
        from models.lessons import Lesson
        from utils.render import markdown_to_html
        self._lesson = lesson
        self.content_html = markdown_to_html(lesson.content)
        self.examples_html = markdown_to_html(lesson.examples)
        self.exercises_html = markdown_to_html(lesson.exercises)
        self.module_title = lesson.module.title if lesson.module else 'Unknown Module'
        self.attachments = lesson.get_attachments()
        ids = [i for i in lesson.get_related_lessons() if str(i).isdigit()]
        related = Lesson.query.filter(Lesson.id.in_([int(i) for i in ids])).all() if ids else []
        self.related_lessons = [
            {'id': r.id, 'title': r.title, 'overview': r.overview,
             'module_title': r.module.title if r.module else ''}
            for r in related
        ]

    def __getattr__(self, name):
        return getattr(self._lesson, name)


def _neighbours(lesson):
    """Previous and next lesson in the same module, by order then id."""
    from models.lessons import Lesson
    siblings = (Lesson.query.filter_by(module_id=lesson.module_id)
                .order_by(Lesson.order, Lesson.id).all()) if lesson.module_id else [lesson]
    i = next((k for k, l in enumerate(siblings) if l.id == lesson.id), 0)
    return (siblings[i - 1] if i > 0 else None,
            siblings[i + 1] if i + 1 < len(siblings) else None)


def _audio_notes(lesson_id):
    """Name of a generated audio presentation, if one exists (served by /audio_notes)."""
    import os
    name = 'presentation'  # TODO: per-lesson audio once generation stores it per lesson
    return name if os.path.exists(f'tests/{name}.wav') else None


def _render_lesson(lesson, preview=False):
    from models.lessons import Notes
    from models.user import User
    user = User.find_by_sub(session['user']['sub'])

    user_notes = ""
    user_progress = {'completed': False, 'percentage': 0}
    if not preview:
        notes_obj = Notes.query.filter_by(lesson_id=lesson.id, user_id=user.id).first()
        if notes_obj:
            user_notes = notes_obj.content
        progress = user.get_lesson_progress(lesson.id)
        if progress:
            user_progress = {
                'completed': progress.is_completed,
                'percentage': progress.percentage_completed,
                'time_spent_minutes': progress.time_spent_minutes,
                'last_accessed': progress.last_accessed.isoformat() if progress.last_accessed else None
            }

    user_data = dict(session['user'], has_api_key=bool(user.encrypted_api_key))
    if preview:
        user_data['mode'] = 'student'  # show exactly what a student sees

    from routes.quiz import card_counts, deck_history, decks_for
    from routes.quiz_authoring import can_edit
    lesson_decks = decks_for(user, lesson_ids=[lesson.id])
    deck_ids = [d.id for d in lesson_decks]

    prev_lesson, next_lesson = _neighbours(lesson)
    return render_template(
        'lessons/view.html',
        lesson=LessonView(lesson),
        user_progress=user_progress,
        prev_lesson=prev_lesson,
        next_lesson=next_lesson,
        user_notes=user_notes,
        audio_notes=_audio_notes(lesson.id),
        user=user_data,
        preview=preview,
        lesson_decks=lesson_decks,
        deck_counts=card_counts(deck_ids),
        deck_history=deck_history(user, deck_ids) if not preview else {},
        editable_deck_ids={d.id for d in lesson_decks if can_edit(d, user, user_data.get('mode'))},
    )


def view_lesson_route(lesson_id):
    from models.lessons import Lesson
    lesson = Lesson.query.get(lesson_id)
    if not lesson:
        return jsonify({"error": "Lesson not found"}), 404
    return _render_lesson(lesson)


def preview_lesson_route(lesson_id):
    """The lesson exactly as a student sees it, read-only (for teachers, e.g. before publishing)."""
    from models.lessons import Lesson
    lesson = Lesson.query.get(lesson_id)
    if not lesson:
        return jsonify({"error": "Lesson not found"}), 404
    return _render_lesson(lesson, preview=True)
