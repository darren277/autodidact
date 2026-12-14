"""Quizzes: deck list, quiz runs, and the JSON API the run page uses.

Pages
    GET  /quizzes                       decks you can use, your history, unfinished runs
    POST /quizzes/<slug>/start          start a run (form: mode=buttons|textbox, repeats)
    POST /quizzes/review/start          start a run through the cards due for review (form: mode)
    GET  /quizzes/run/<attempt id>      the run page

API (JSON; the run page drives these)
    GET  /api/quiz/<attempt id>/card    the card on screen (dealing one if needed)
    POST /api/quiz/<attempt id>/answer  {"answer": ..., "response_ms": ...}

Each response carries {"card", "done", "stats"} and, after an answer, "result". When a
run is done, "summary" (from the recorded answers) replaces the card.

The first answer to each card in a run also updates the user's spaced-repetition schedule
for it (lib.quiz.schedule).

Authoring generated quizzes (teacher mode) lives in routes/quiz_authoring.py.
"""
from datetime import datetime

from flask import Blueprint, abort, current_app, jsonify, redirect, render_template, request, session, url_for
from sqlalchemy import JSON, case, func, or_

from database import db
from lib.quiz import runs, schedule
from lib.quiz.engine import FlashcardDeck
from models.quiz import Deck, DeckCard, QuizAnswer, QuizAttempt
from models.user import User
from routes.quiz_authoring import can_edit

bp = Blueprint('quiz', __name__)

MODES = {'buttons': 'Multiple choice', 'textbox': 'Type the answer'}
EXPIRED_ERROR = "This quiz run has expired. Start the deck again."


def _redis():
    return current_app.extensions['redis']


def _user() -> User:
    return User.find_by_sub(session['user']['sub'])


def visible_decks(user):
    """Shared decks and the user's own; drafts only to their owner."""
    return Deck.query.filter(or_(Deck.owner_id.is_(None), Deck.owner_id == user.id),
                             or_(Deck.status == 'published', Deck.owner_id == user.id))


# --- shared helpers (also used by the lesson, module-complete and practice pages) ------

def decks_for(user, lesson_ids=(), module_ids=()):
    """Decks the user can use that are attached to any of these lessons or modules."""
    lesson_ids, module_ids = list(lesson_ids), list(module_ids)
    if not lesson_ids and not module_ids:
        return []
    attached = or_(Deck.lesson_id.in_(lesson_ids or [-1]), Deck.module_id.in_(module_ids or [-1]))
    return visible_decks(user).filter(attached).order_by(Deck.name).all()


def card_counts(deck_ids=None) -> dict:
    q = db.session.query(DeckCard.deck_id, func.count()).filter(DeckCard.retired_at.is_(None))
    if deck_ids is not None:
        q = q.filter(DeckCard.deck_id.in_(list(deck_ids) or [-1]))
    return dict(q.group_by(DeckCard.deck_id).all())


def deck_history(user, deck_ids=None) -> dict:
    """{deck_id: {answers, accuracy, last, finished}} for this user's answers.

    Answers count toward the deck their card belongs to, including ones given in review runs.
    """
    q = (db.session.query(DeckCard.deck_id, func.count(QuizAnswer.id),
                          func.sum(case((QuizAnswer.correct, 1), else_=0)), func.max(QuizAnswer.answered_at))
         .select_from(QuizAnswer)
         .join(QuizAttempt, QuizAnswer.attempt_id == QuizAttempt.id)
         .join(DeckCard, DeckCard.id == QuizAnswer.card_id)
         .filter(QuizAttempt.user_id == user.id))
    if deck_ids is not None:
        q = q.filter(DeckCard.deck_id.in_(list(deck_ids) or [-1]))
    history = {deck_id: {'answers': n, 'accuracy': right / n if n else None, 'last': last, 'finished': 0}
               for deck_id, n, right, last in q.group_by(DeckCard.deck_id).all()}
    for deck_id, finished in (db.session.query(QuizAttempt.deck_id, func.count())
                              .filter(QuizAttempt.user_id == user.id, QuizAttempt.finished_at.isnot(None))
                              .group_by(QuizAttempt.deck_id).all()):
        if deck_id in history:
            history[deck_id]['finished'] = finished
    return history


def decks_completed(user) -> int:
    """Distinct decks this user has finished at least once (review runs don't count)."""
    return (db.session.query(func.count(func.distinct(QuizAttempt.deck_id)))
            .filter(QuizAttempt.user_id == user.id, QuizAttempt.finished_at.isnot(None),
                    QuizAttempt.deck_id.isnot(None)).scalar() or 0)


def _own_attempt(attempt_id) -> QuizAttempt:
    attempt = db.session.get(QuizAttempt, attempt_id)
    if attempt is None or attempt.user_id != _user().id:
        abort(404)
    return attempt


# --- pages --------------------------------------------------------------------------

@bp.get('/quizzes')
def index():
    user = _user()
    decks = visible_decks(user).order_by(Deck.name).all()

    counts = card_counts()
    history = deck_history(user)

    r = _redis()
    unfinished = [a for a in QuizAttempt.query.filter_by(user_id=user.id, finished_at=None)
                  .order_by(QuizAttempt.started_at.desc()).limit(20)
                  if runs.exists(r, a.id)]

    return render_template('quiz/index.html', active_page='quizzes', decks=decks, counts=counts,
                           history=history, unfinished=unfinished, modes=MODES,
                           review=schedule.summary(user),
                           editable_ids={d.id for d in decks if can_edit(d, user, session['user'].get('mode'))})


@bp.post('/quizzes/<slug>/start')
def start(slug):
    user = _user()
    deck = visible_decks(user).filter(Deck.slug == slug).first_or_404()
    mode = request.form.get('mode', 'buttons')
    if mode not in MODES:
        abort(400)
    repeats = max(1, min(request.form.get('repeats', 1, type=int), 5))
    cards = [c.to_engine_card() for c in deck.active_cards()]
    if not cards:
        abort(400, "This deck has no cards.")

    attempt = QuizAttempt(deck_id=deck.id, user_id=user.id, mode=mode, repeats=repeats)
    db.session.add(attempt)
    db.session.commit()
    runs.save(_redis(), attempt.id, FlashcardDeck(cards, n=repeats))
    return redirect(url_for('quiz.run', attempt_id=attempt.id))


@bp.post('/quizzes/review/start')
def review_start():
    """A run through the user's most overdue cards, across decks."""
    user = _user()
    mode = request.form.get('mode', 'buttons')
    if mode not in MODES:
        abort(400)
    due = schedule.due(user)
    if not due:
        return redirect(url_for('quiz.index') + '#review')
    cards = [r.card.to_engine_card() for r in due]

    # Pair-card distractors come from each card's whole deck, not just the cards due.
    # Pair cards can store missing choices as either SQL NULL or JSON null.
    deck_ids = {c.group for c in cards}
    pools = {}
    for deck_id, back in (db.session.query(DeckCard.deck_id, DeckCard.back)
                          .filter(DeckCard.deck_id.in_(deck_ids), DeckCard.retired_at.is_(None),
                                  or_(DeckCard.choices.is_(None), DeckCard.choices == JSON.NULL))):
        pools.setdefault(deck_id, []).append(back)

    attempt = QuizAttempt(kind='review', deck_id=None, user_id=user.id, mode=mode, repeats=1)
    db.session.add(attempt)
    db.session.commit()
    runs.save(_redis(), attempt.id, FlashcardDeck(cards, answer_pools=pools))
    return redirect(url_for('quiz.run', attempt_id=attempt.id))


@bp.get('/quizzes/run/<uuid:attempt_id>')
def run(attempt_id):
    attempt = _own_attempt(attempt_id)
    return render_template('quiz/run.html', active_page='quizzes', attempt=attempt, deck=attempt.deck,
                           title=attempt.deck.name if attempt.deck else 'Review',
                           mode_label=MODES.get(attempt.mode, attempt.mode))


# --- API ----------------------------------------------------------------------------

def _summary(attempt: QuizAttempt) -> dict:
    """Results of a run, from its recorded answers."""
    answers = QuizAnswer.query.filter_by(attempt_id=attempt.id).order_by(QuizAnswer.id).all()
    right = sum(a.correct for a in answers)
    missed, seen = [], set()
    for a in answers:
        if not a.correct and a.card_id not in seen:
            seen.add(a.card_id)
            card = a.card.to_engine_card()
            missed.append({'question': card.front, 'answer': card.answer_text,
                           'explanation': card.explanation})
    return {'answers': len(answers), 'correct': right,
            'accuracy': right / len(answers) if answers else None, 'missed': missed}


def _payload(attempt: QuizAttempt, deck: FlashcardDeck | None, result: dict | None = None):
    if attempt.finished_at is not None:
        return jsonify({'result': result, 'card': None, 'done': True, 'stats': deck.stats if deck else None,
                        'summary': _summary(attempt)})
    deal = deck.current or deck.deal(multiple_choice=attempt.mode == 'buttons')
    return jsonify({'result': result, 'card': deal.to_json(), 'done': False, 'stats': deck.stats})


@bp.get('/api/quiz/<uuid:attempt_id>/card')
def current_card(attempt_id):
    attempt = _own_attempt(attempt_id)
    if attempt.finished_at is not None:
        return _payload(attempt, None)
    r = _redis()
    try:
        with runs.locked(r, attempt.id):
            deck = runs.load(r, attempt.id)
            response = _payload(attempt, deck)
            runs.save(r, attempt.id, deck)  # persist the newly dealt card
            return response
    except runs.RunExpired:
        return jsonify({'error': EXPIRED_ERROR, 'expired': True}), 409
    except runs.RunBusy:
        return jsonify({'error': 'Busy, please try again.'}), 409


@bp.post('/api/quiz/<uuid:attempt_id>/answer')
def answer(attempt_id):
    attempt = _own_attempt(attempt_id)
    if attempt.finished_at is not None:
        return jsonify({'error': 'This run is already finished.'}), 409
    body = request.get_json(silent=True) or {}
    if 'answer' not in body:
        return jsonify({'error': "Missing 'answer'"}), 400

    r = _redis()
    try:
        with runs.locked(r, attempt.id):
            deck = runs.load(r, attempt.id)
            deal = deck.current
            if deal is None:
                return jsonify({'error': 'No card is waiting for an answer.'}), 409
            result = deck.check(body['answer'])

            response_ms = body.get('response_ms')
            schedule.record(attempt.user_id, deal.card.id, attempt.id, result['correct'])
            db.session.add(QuizAnswer(
                attempt_id=attempt.id, card_id=deal.card.id, given=body['answer'],
                options_shown=deal.options, correct=result['correct'],
                response_ms=int(response_ms) if isinstance(response_ms, (int, float)) and response_ms >= 0 else None,
            ))
            if deck.done:
                attempt.finished_at = datetime.utcnow()
            db.session.commit()

            response = _payload(attempt, deck, result)
            if deck.done:
                runs.discard(r, attempt.id)
            else:
                runs.save(r, attempt.id, deck)
            return response
    except runs.RunExpired:
        return jsonify({'error': EXPIRED_ERROR, 'expired': True}), 409
    except runs.RunBusy:
        return jsonify({'error': 'Busy, please try again.'}), 409
