"""Spaced repetition: when each user should see each card again.

A simplified SM-2 with two grades (right or wrong), kept per user and card in `card_review`:

* right: 1 day after the first success, 3 days after the second in a row, then the previous
  interval times the card's ease (2.5 to start), capped at a year;
* wrong: due again in 10 minutes, streak back to zero, ease down 0.2 (never below 1.3).

Only the first answer to a card in each run counts. A missed card comes back later in the
same run until it is answered correctly, and those retries shouldn't push it out to days
away.

A card joins a user's schedule the first time they answer it in any run. "Review due"
runs (kind 'review') deal the most overdue cards across every deck the user can see.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import or_

from database import db
from models.quiz import CardReview, Deck, DeckCard, QuizAnswer

FIRST_INTERVAL_DAYS = 1.0
SECOND_INTERVAL_DAYS = 3.0
MAX_INTERVAL_DAYS = 365.0
START_EASE = 2.5
MIN_EASE = 1.3
EASE_PENALTY = 0.2
RELEARN_DELAY = timedelta(minutes=10)
REVIEW_BATCH = 20  # most cards dealt in one review run


def apply_grade(review: CardReview, correct: bool, now: datetime) -> CardReview:
    """Update one schedule row for a right or wrong answer at `now`."""
    if review.ease is None:
        review.ease = START_EASE
    review.reps = review.reps or 0
    review.lapses = review.lapses or 0
    if correct:
        review.reps += 1
        if review.reps == 1:
            interval = FIRST_INTERVAL_DAYS
        elif review.reps == 2:
            interval = SECOND_INTERVAL_DAYS
        else:
            interval = (review.interval_days or SECOND_INTERVAL_DAYS) * review.ease
        review.interval_days = min(interval, MAX_INTERVAL_DAYS)
        review.due_at = now + timedelta(days=review.interval_days)
    else:
        if review.reps or review.interval_days:  # forgot something it had learned
            review.lapses += 1
        review.reps = 0
        review.interval_days = 0.0
        review.ease = max(MIN_EASE, review.ease - EASE_PENALTY)
        review.due_at = now + RELEARN_DELAY
    review.last_reviewed_at = now
    return review


def record(user_id: int, card_id: int, attempt_id, correct: bool, now: datetime | None = None) -> CardReview | None:
    """Schedule `card_id` for the user, if this is its first answer in this run.

    Call before the QuizAnswer for this answer is added. Returns the updated row, or None
    when the answer was a retry within the run. The caller commits.
    """
    now = now or datetime.utcnow()
    retry = db.session.query(QuizAnswer.id).filter_by(attempt_id=attempt_id, card_id=card_id).first()
    if retry:
        return None
    review = CardReview.query.filter_by(user_id=user_id, card_id=card_id).with_for_update().first()
    if review is None:
        review = CardReview(user_id=user_id, card_id=card_id, ease=START_EASE, reps=0, lapses=0,
                            interval_days=0.0, due_at=now)
        db.session.add(review)
    return apply_grade(review, correct, now)


def _scheduled(user):
    """This user's schedule rows for live cards in decks they can still see."""
    return (CardReview.query.join(DeckCard, DeckCard.id == CardReview.card_id)
            .join(Deck, Deck.id == DeckCard.deck_id)
            .filter(CardReview.user_id == user.id, DeckCard.retired_at.is_(None),
                    or_(Deck.owner_id.is_(None), Deck.owner_id == user.id),
                    or_(Deck.status == 'published', Deck.owner_id == user.id)))


def due(user, now: datetime | None = None, limit: int | None = REVIEW_BATCH) -> list[CardReview]:
    """Cards due now, most overdue first."""
    q = _scheduled(user).filter(CardReview.due_at <= (now or datetime.utcnow())).order_by(CardReview.due_at)
    return q.limit(limit).all() if limit else q.all()


def due_count(user, now: datetime | None = None) -> int:
    return _scheduled(user).filter(CardReview.due_at <= (now or datetime.utcnow())).count()


def next_due_at(user, now: datetime | None = None) -> datetime | None:
    """When the next card falls due, if nothing is due now."""
    row = (_scheduled(user).filter(CardReview.due_at > (now or datetime.utcnow()))
           .order_by(CardReview.due_at).first())
    return row.due_at if row else None


def summary(user, now: datetime | None = None) -> dict:
    """What the Quizzes, Practice and dashboard pages show."""
    now = now or datetime.utcnow()
    count = due_count(user, now)
    return {'due': count, 'scheduled': _scheduled(user).count(),
            'next_due_at': None if count else next_due_at(user, now)}
