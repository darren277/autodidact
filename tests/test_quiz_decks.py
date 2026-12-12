"""Quiz decks: JSON import into the database, and running a stored deck through the engine."""
import json
from pathlib import Path

from database import db
from lib.quiz.decks import import_deck_data, import_decks
from lib.quiz.engine import FlashcardDeck
from models.quiz import Deck, DeckCard, QuizAnswer, QuizAttempt

DECKS = Path(__file__).parent.parent / "decks"


def test_import_sample_decks(app, clean_db):
    with app.app_context():
        results = {r.slug: r for r in import_decks(DECKS)}
        assert results["state_capitals"].added == 50 and results["sample_questions"].added == 3
        caps = Deck.query.filter_by(slug="state_capitals").one()
        assert caps.kind == "pairs" and caps.owner_id is None and caps.source == "json"
        q = Deck.query.filter_by(slug="sample_questions").one()
        assert q.kind == "questions"
        multi = next(c for c in q.cards if c.correct and len(c.correct) > 1)
        assert multi.correct == ["A", "C"] and set(multi.choices) == {"A", "B", "C", "D"}


def test_reimport_keeps_ids_and_retires_removed_cards(app, clean_db):
    with app.app_context():
        import_deck_data("d", {"name": "D", "cards": {"Ohio": "Columbus", "Texas": "Austin"}})
        ids = {c.front: c.id for c in DeckCard.query}

        r = import_deck_data("d", {"name": "D2", "cards": {"Texas": "Austin!", "Utah": "Salt Lake City"}})
        assert (r.added, r.updated, r.retired) == (1, 1, 1)
        texas = DeckCard.query.filter_by(front="Texas").one()
        assert texas.id == ids["Texas"] and texas.back == "Austin!"
        assert DeckCard.query.filter_by(front="Ohio").one().retired_at is not None
        assert Deck.query.one().name == "D2"

        r = import_deck_data("d", {"cards": {"Ohio": "Columbus"}})  # Ohio comes back
        ohio = DeckCard.query.filter_by(front="Ohio").one()
        assert ohio.id == ids["Ohio"] and ohio.retired_at is None
        assert [c.front for c in Deck.query.one().active_cards()] == ["Ohio"]


def test_legacy_keys_and_duplicates(app, clean_db):
    legacy = {"cards": [
        {"Question": "Q1?", "Answers": [{"Letter": "a", "Answer": "x"}, {"Letter": "b", "Answer": "y"}],
         "Correct": "B", "Explanation": "None"},
        {"Question": "Q1?", "Answers": [], "Correct": []},  # duplicate front
    ]}
    with app.app_context():
        r = import_deck_data("legacy", legacy)
        assert (r.added, r.duplicates) == (1, 1)
        card = DeckCard.query.one()
        assert card.choices == {"A": "x", "B": "y"} and card.correct == ["B"] and card.explanation == ""


def test_stored_deck_runs_in_the_engine(app, clean_db):
    with app.app_context():
        import_decks(DECKS)
        deck = Deck.query.filter_by(slug="sample_questions").one()
        engine = FlashcardDeck([c.to_engine_card() for c in deck.active_cards()])
        answers = {c.front: c.correct for c in deck.cards}
        while not engine.done:
            deal = engine.deal()
            assert deal.card.id in {c.id for c in deck.cards}  # engine cards carry DB ids
            keys = answers[deal.card.front]
            assert engine.check(keys if deal.card.multi else keys[0])["correct"]
        assert engine.stats["completion"] == 1


def test_deleting_a_deck_removes_its_cards_and_history(app, clean_db, client):
    client.get("/login/dev")
    with app.app_context():
        from models.user import User
        import_deck_data("d", {"cards": {"a": "b"}})
        deck, card, user = Deck.query.one(), DeckCard.query.one(), User.query.one()
        attempt = QuizAttempt(deck_id=deck.id, user_id=user.id, mode="buttons")
        db.session.add(attempt); db.session.flush()
        db.session.add(QuizAnswer(attempt_id=attempt.id, card_id=card.id, given="A", correct=True))
        db.session.commit()

        db.session.delete(deck)
        db.session.commit()
        assert DeckCard.query.count() == QuizAttempt.query.count() == QuizAnswer.query.count() == 0


def test_sample_decks_are_valid_json():
    for path in DECKS.glob("*.json"):
        assert "cards" in json.loads(path.read_text(encoding="utf-8")), path.name
