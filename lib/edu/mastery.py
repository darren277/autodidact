"""Mastery: how much of a subject, course or learning objective a user knows right now, from their quiz cards.

Per card, the predicted chance of recalling it today, from its spaced-repetition row (lib.quiz.schedule):

* never answered: 0 (not learned yet, so mastery reflects coverage as well as retention);
* last answer wrong (streak 0): 0;
* otherwise an exponential forgetting curve, R = 0.9 ** (days since last review / interval). SM-2 schedules the
  next review for when recall has fallen to about 90 %, so a card is at 0.9 on its due date, higher before it and
  lower the longer it is overdue.

Mastery of a group of cards is their mean recall. Cards are grouped by

* subject code: the deck's subject_code, else the code of the course the card belongs to (through its learning
  objective, else its deck's lesson or module). Dotted codes roll up: a card under "2.3.5.3" also counts toward
  "2.3.5", "2.3" and "2". Codes can come from any classification; nothing here depends on one;
* learning objective (DeckCard.objective_id) and course.

Only live cards in decks the user can see count (shared and their own; drafts only their own).
"""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime

from sqlalchemy import or_

RECALL_AT_DUE = 0.9
LN_AT_DUE = math.log(RECALL_AT_DUE)
MIN_INTERVAL_DAYS = 0.25


def recall(review, now: datetime) -> float:
    """Predicted recall of one card now (0..1); review is its CardReview row or None."""
    if review is None or review.last_reviewed_at is None or not review.reps:
        return 0.0
    days = max(0.0, (now - review.last_reviewed_at).total_seconds() / 86400)
    interval = max(review.interval_days or 0.0, MIN_INTERVAL_DAYS)
    return math.exp(LN_AT_DUE * days / interval)


def _ancestors(code: str) -> list[str]:
    """"2.3.5.3" -> ["2.3.5.3", "2.3.5", "2.3", "2"]; a code without dots is just itself."""
    parts = code.split('.')
    return ['.'.join(parts[:i]) for i in range(len(parts), 0, -1) if all(parts[:i])]


class _Acc:
    __slots__ = ('total', 'cards', 'seen', 'due')

    def __init__(self):
        self.total, self.cards, self.seen, self.due = 0.0, 0, 0, 0

    def add(self, r: float, seen: bool, due: bool):
        self.total += r
        self.cards += 1
        self.seen += seen
        self.due += due

    def json(self, **extra) -> dict:
        return {'mastery': round(self.total / self.cards, 4) if self.cards else 0.0, 'cards': self.cards,
                'seen': self.seen, 'due': self.due, **extra}


def card_subjects(cards, decks: dict, lessons: dict, modules: dict, courses: dict, objectives: dict) -> dict:
    """{card id: (subject code or None, course id or None)} by the precedence in the module docstring."""
    def course_of_lesson(lesson_id):
        module_id = lessons.get(lesson_id)
        return modules.get(module_id)

    out = {}
    for c in cards:
        deck = decks[c.deck_id]
        course_id = None
        if c.objective_id and objectives.get(c.objective_id):
            course_id = course_of_lesson(objectives[c.objective_id])
        if course_id is None and deck.lesson_id:
            course_id = course_of_lesson(deck.lesson_id)
        if course_id is None and deck.module_id:
            course_id = modules.get(deck.module_id)
        out[c.id] = (deck.subject_code or courses.get(course_id, {}).get('subject_code'), course_id)
    return out


def mastery(user, now: datetime | None = None) -> dict:
    """{as_of, subjects: {code: {...}}, objectives: {id: {...}}, courses: {id: {...}}} for this user."""
    from database import db
    from models.curriculum import LearningObjective
    from models.lessons import Course, Lesson, Module
    from models.quiz import CardReview, Deck, DeckCard

    now = now or datetime.utcnow()
    decks = {d.id: d for d in Deck.query.filter(or_(Deck.owner_id.is_(None), Deck.owner_id == user.id),
                                                or_(Deck.status == 'published', Deck.owner_id == user.id))}
    cards = (DeckCard.query.filter(DeckCard.deck_id.in_(list(decks) or [-1]), DeckCard.retired_at.is_(None))
             .all())
    reviews = {r.card_id: r for r in CardReview.query.filter_by(user_id=user.id)}
    lessons = dict(db.session.query(Lesson.id, Lesson.module_id).all())
    modules = dict(db.session.query(Module.id, Module.course_id).all())
    courses = {i: {'title': t, 'code': code, 'subject_code': s}
               for i, t, code, s in db.session.query(Course.id, Course.title, Course.code, Course.subject_code)}
    objectives = dict(db.session.query(LearningObjective.id, LearningObjective.lesson_id).all())
    where = card_subjects(cards, decks, lessons, modules, courses, objectives)

    subjects, direct, by_objective, by_course = defaultdict(_Acc), set(), defaultdict(_Acc), defaultdict(_Acc)
    for c in cards:
        review = reviews.get(c.id)
        r = recall(review, now)
        seen = review is not None
        due = bool(review and review.due_at and review.due_at <= now)
        code, course_id = where[c.id]
        if code:
            direct.add(code)
            for k in _ancestors(code):
                subjects[k].add(r, seen, due)
        if c.objective_id:
            by_objective[c.objective_id].add(r, seen, due)
        if course_id:
            by_course[course_id].add(r, seen, due)

    obj_rows = {}
    if by_objective:
        for o in LearningObjective.query.filter(LearningObjective.id.in_(list(by_objective))):
            obj_rows[o.id] = {'code': o.code, 'statement': o.statement, 'lesson_id': o.lesson_id,
                              'blooms_level': o.blooms_level}
    return {
        'as_of': now.isoformat(timespec='seconds') + 'Z',
        'model': f'mean predicted recall per card (R = {RECALL_AT_DUE} ** (days since review / interval); '
                 f'unanswered or last missed = 0)',
        'subjects': {k: a.json(direct=k in direct) for k, a in sorted(subjects.items())},
        'objectives': {str(k): a.json(**obj_rows.get(k, {})) for k, a in sorted(by_objective.items())},
        'courses': {str(k): a.json(**courses.get(k, {})) for k, a in sorted(by_course.items())},
    }
