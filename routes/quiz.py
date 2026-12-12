"""Quizzes: deck list, quiz runs, and the JSON API the run page uses.

Pages
    GET  /quizzes                       decks you can use, your history, unfinished runs
    POST /quizzes/<slug>/start          start a run (form: mode=buttons|textbox, repeats)
    GET  /quizzes/run/<attempt id>      the run page

API (JSON; the run page drives these)
    GET  /api/quiz/<attempt id>/card    the card on screen (dealing one if needed)
    POST /api/quiz/<attempt id>/answer  {"answer": ..., "response_ms": ...}

Each response carries {"card", "done", "stats"} and, after an answer, "result". When a
run is done, "summary" (from the recorded answers) replaces the card.
"""
from datetime import datetime

from flask import Blueprint, abort, current_app, jsonify, redirect, render_template, request, session, url_for
from sqlalchemy import case, func, or_

from database import db
from lib.quiz import runs
from lib.quiz.engine import FlashcardDeck
from models.quiz import Deck, DeckCard, QuizAnswer, QuizAttempt
from models.user import User

bp = Blueprint('quiz', __name__)

MODES = {'buttons': 'Multiple choice', 'textbox': 'Type the answer'}
EXPIRED_ERROR = "This quiz run has expired. Start the deck again."


def _redis():
    return current_app.extensions['redis']


def _user() -> User:
    return User.find_by_sub(session['user']['sub'])


def _visible_decks(user):
    return Deck.query.filter(or_(Deck.owner_id.is_(None), Deck.owner_id == user.id))


def _own_attempt(attempt_id) -> QuizAttempt:
    attempt = db.session.get(QuizAttempt, attempt_id)
    if attempt is None or attempt.user_id != _user().id:
        abort(404)
    return attempt


# --- pages --------------------------------------------------------------------------

@bp.get('/quizzes')
def index():
    user = _user()
    decks = _visible_decks(user).order_by(Deck.name).all()

    counts = dict(db.session.query(DeckCard.deck_id, func.count())
                  .filter(DeckCard.retired_at.is_(None)).group_by(DeckCard.deck_id).all())
    history = {
        deck_id: {'answers': n, 'accuracy': right / n if n else None, 'last': last}
        for deck_id, n, right, last in db.session.query(
            QuizAttempt.deck_id, func.count(QuizAnswer.id),
            func.sum(case((QuizAnswer.correct, 1), else_=0)), func.max(QuizAnswer.answered_at))
        .join(QuizAnswer, QuizAnswer.attempt_id == QuizAttempt.id)
        .filter(QuizAttempt.user_id == user.id).group_by(QuizAttempt.deck_id).all()
    }

    r = _redis()
    unfinished = [a for a in QuizAttempt.query.filter_by(user_id=user.id, finished_at=None)
                  .order_by(QuizAttempt.started_at.desc()).limit(20)
                  if runs.exists(r, a.id)]

    return render_template('quiz/index.html', active_page='quizzes', decks=decks, counts=counts,
                           history=history, unfinished=unfinished, modes=MODES)


@bp.post('/quizzes/<slug>/start')
def start(slug):
    user = _user()
    deck = _visible_decks(user).filter(Deck.slug == slug).first_or_404()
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


@bp.get('/quizzes/run/<uuid:attempt_id>')
def run(attempt_id):
    attempt = _own_attempt(attempt_id)
    return render_template('quiz/run.html', active_page='quizzes', attempt=attempt, deck=attempt.deck,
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
