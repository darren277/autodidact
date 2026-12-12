""""""
from flask import render_template, session


def practice_route():
    """Exercises to revisit: from lessons the user has studied first, then the rest."""
    from datetime import datetime
    from models.lessons import Lesson, UserProgress
    from models.user import User
    from utils.render import markdown_to_html

    user = User.find_by_sub(session['user']['sub'])
    lessons = [l for l in Lesson.query.order_by(Lesson.module_id, Lesson.order, Lesson.id).all()
               if (l.exercises or '').strip()]
    progress = {p.lesson_id: p for p in UserProgress.query.filter_by(user_id=user.id).all()}

    def card(lesson):
        p = progress.get(lesson.id)
        return {
            'id': lesson.id,
            'title': lesson.title,
            'module_title': lesson.module.title if lesson.module else '',
            'difficulty': lesson.difficulty,
            'exercises_html': markdown_to_html(lesson.exercises),
            'completed': bool(p and p.is_completed),
            'percentage': p.percentage_completed if p else 0,
            'last_accessed': p.last_accessed if p else None,
        }

    studied = [card(l) for l in lessons if l.id in progress and
               (progress[l.id].is_completed or (progress[l.id].percentage_completed or 0) > 0)]
    studied.sort(key=lambda c: c['last_accessed'] or datetime.min, reverse=True)
    studied_ids = {c['id'] for c in studied}
    more = [card(l) for l in lessons if l.id not in studied_ids]

    return render_template('practice.html', active_page='practice', studied=studied, more=more)
