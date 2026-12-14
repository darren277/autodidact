"""Quiz decks, cards, attempts and answers (merged in from the `flashcards` app).

deck ──< deck_card ──< quiz_answer >── quiz_attempt >── deck
                     └──< card_review >── user

* A deck is shared (owner_id NULL, e.g. imported from decks/*.json) or belongs to a user,
  and may be attached to a lesson or a module.
* Cards keep their id across re-imports (matched on deck + a hash of the front text).
  Cards dropped from a source are retired, not deleted, so answer history survives.
* A deck is a draft (visible only to its owner, e.g. a generated quiz under review) or
  published.
* Every answer is recorded, and the first answer to a card in each run updates that user's
  spaced-repetition schedule for it (card_review; see lib.quiz.schedule).
* A run is through one deck (kind 'deck') or through the cards due for review across
  decks (kind 'review', no deck).

Card shapes match lib.quiz.engine.Card: pair cards (front/back) or question cards
(own lettered `choices` plus `correct` letters).
"""
import hashlib
import uuid
from datetime import datetime

from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import JSONB

from database import db

JSONType = JSON().with_variant(JSONB(), "postgresql")


def front_key(front: str) -> str:
    """A card's identity within its deck: sha256 of the normalised front text."""
    return hashlib.sha256(" ".join(front.split()).casefold().encode()).hexdigest()


class Deck(db.Model):
    __tablename__ = 'deck'

    id = db.Column(db.Integer, primary_key=True)
    slug = db.Column(db.String(200), unique=True, nullable=False)
    name = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=False, default='')
    kind = db.Column(db.String(20), nullable=False)  # 'pairs' or 'questions'
    source = db.Column(db.String(20), nullable=False, default='json')  # json, manual, generated
    owner_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='CASCADE'), nullable=True, index=True)
    lesson_id = db.Column(db.Integer, db.ForeignKey('lesson.id', ondelete='SET NULL'), nullable=True, index=True)
    module_id = db.Column(db.Integer, db.ForeignKey('module.id', ondelete='SET NULL'), nullable=True, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    status = db.Column(db.String(20), nullable=False, default='published', server_default='published')
    # Optional subject classification code; overrides the code of the course the deck belongs to (lib.edu.mastery).
    subject_code = db.Column(db.String(50), nullable=True, index=True)

    lesson = db.relationship('Lesson')
    module = db.relationship('Module')
    cards = db.relationship('DeckCard', backref='deck', lazy=True, order_by='DeckCard.position',
                            cascade='all, delete-orphan', passive_deletes=True)

    @property
    def is_draft(self) -> bool:
        return self.status == 'draft'

    def active_cards(self):
        return [c for c in self.cards if c.retired_at is None]

    def __repr__(self):
        return f"Deck({self.slug!r})"


class DeckCard(db.Model):
    __tablename__ = 'deck_card'
    __table_args__ = (db.UniqueConstraint('deck_id', 'front_key'),)

    id = db.Column(db.Integer, primary_key=True)
    deck_id = db.Column(db.Integer, db.ForeignKey('deck.id', ondelete='CASCADE'), nullable=False, index=True)
    position = db.Column(db.Integer, nullable=False, default=0)
    front = db.Column(db.Text, nullable=False)
    front_key = db.Column(db.String(64), nullable=False)
    back = db.Column(db.Text, nullable=False, default='')
    choices = db.Column(JSONType, nullable=True)   # question cards: {"A": "...", ...}
    correct = db.Column(JSONType, nullable=True)   # question cards: ["D"] or ["A", "C"]
    explanation = db.Column(db.Text, nullable=False, default='')
    retired_at = db.Column(db.DateTime, nullable=True)
    # The learning objective this card assesses, if any: retention on it feeds that objective's mastery.
    objective_id = db.Column(db.Integer, db.ForeignKey('learning_objective.id', ondelete='SET NULL'),
                             nullable=True, index=True)

    def to_engine_card(self):
        from lib.quiz.engine import Card
        return Card(front=self.front, back=self.back, choices=self.choices,
                    correct=tuple(self.correct or ()), explanation=self.explanation, id=self.id,
                    group=self.deck_id)


class QuizAttempt(db.Model):
    """One run through a deck by a user."""
    __tablename__ = 'quiz_attempt'

    id = db.Column(db.Uuid, primary_key=True, default=uuid.uuid4)
    kind = db.Column(db.String(20), nullable=False, default='deck', server_default='deck')  # 'deck' or 'review'
    deck_id = db.Column(db.Integer, db.ForeignKey('deck.id', ondelete='CASCADE'), nullable=True, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='CASCADE'), nullable=False, index=True)
    mode = db.Column(db.String(20), nullable=False)  # 'buttons' (multiple choice) or 'textbox'
    repeats = db.Column(db.Integer, nullable=False, default=1)
    started_at = db.Column(db.DateTime, default=datetime.utcnow)
    finished_at = db.Column(db.DateTime, nullable=True)

    deck = db.relationship('Deck')
    answers = db.relationship('QuizAnswer', backref='attempt', lazy=True,
                              cascade='all, delete-orphan', passive_deletes=True)


class QuizAnswer(db.Model):
    __tablename__ = 'quiz_answer'

    id = db.Column(db.Integer, primary_key=True)
    attempt_id = db.Column(db.Uuid, db.ForeignKey('quiz_attempt.id', ondelete='CASCADE'), nullable=False, index=True)
    card_id = db.Column(db.Integer, db.ForeignKey('deck_card.id', ondelete='CASCADE'), nullable=False, index=True)
    given = db.Column(JSONType, nullable=False)          # option key, list of keys, or typed text
    options_shown = db.Column(JSONType, nullable=True)
    correct = db.Column(db.Boolean, nullable=False)
    response_ms = db.Column(db.Integer, nullable=True)   # time from card shown to answer
    answered_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

    card = db.relationship('DeckCard')


class CardReview(db.Model):
    """One user's spaced-repetition schedule for one card (created on their first answer)."""
    __tablename__ = 'card_review'
    __table_args__ = (db.UniqueConstraint('user_id', 'card_id'),)

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='CASCADE'), nullable=False, index=True)
    card_id = db.Column(db.Integer, db.ForeignKey('deck_card.id', ondelete='CASCADE'), nullable=False, index=True)
    due_at = db.Column(db.DateTime, nullable=False, index=True)
    interval_days = db.Column(db.Float, nullable=False, default=0)
    ease = db.Column(db.Float, nullable=False, default=2.5)
    reps = db.Column(db.Integer, nullable=False, default=0)      # correct in a row
    lapses = db.Column(db.Integer, nullable=False, default=0)    # times missed after first learning
    last_reviewed_at = db.Column(db.DateTime, nullable=True)

    card = db.relationship('DeckCard')
