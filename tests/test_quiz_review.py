"""Spaced repetition: the schedule's arithmetic, recording from runs, and review runs."""
import re
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from database import db
from lib.quiz import schedule
from lib.quiz.decks import import_deck_data
from lib.quiz.engine import Card, FlashcardDeck
from models.quiz import CardReview, Deck, DeckCard, QuizAttempt
from models.user import User

T0 = datetime(2026, 1, 1, 12, 0)


def _days(review):
    return (review.due_at - review.last_reviewed_at) / timedelta(days=1)


# --- arithmetic ---------------------------------------------------------------------------

def test_intervals_grow_on_success_and_reset_on_a_miss():
    r = CardReview(ease=2.5, reps=0, lapses=0, interval_days=0.0)
    assert _days(schedule.apply_grade(r, True, T0)) == 1
    assert _days(schedule.apply_grade(r, True, T0)) == 3
    assert _days(schedule.apply_grade(r, True, T0)) == 7.5
    assert _days(schedule.apply_grade(r, True, T0)) == pytest.approx(18.75)

    schedule.apply_grade(r, False, T0)
    assert r.due_at == T0 + timedelta(minutes=10)
    assert (r.reps, r.lapses, r.interval_days) == (0, 1, 0.0)
    assert r.ease == pytest.approx(2.3)
    assert _days(schedule.apply_grade(r, True, T0)) == 1  # relearning starts over


def test_ease_floor_and_interval_cap():
    r = CardReview(ease=2.5, reps=0, lapses=0, interval_days=0.0)
    for _ in range(10):
        schedule.apply_grade(r, False, T0)
    assert r.ease == schedule.MIN_EASE
    assert r.lapses == 0  # never learned, so these aren't lapses
    r = CardReview(ease=3.0, reps=5, lapses=0, interval_days=300.0)
    assert _days(schedule.apply_grade(r, True, T0)) == schedule.MAX_INTERVAL_DAYS


def test_mixed_run_draws_distractors_from_each_cards_own_deck():
    cards = [Card("Ohio", "Columbus", group=1), Card("42", "int", group=2)]
    pools = {1: ["Columbus", "Austin", "Denver"], 2: ["int", "str", "float"]}
    deck = FlashcardDeck(cards, answer_pools=pools)
    for _ in range(20):
        deal = deck.deal()
        texts = set(deal.options.values())
        assert texts <= set(pools[deal.card.group])
        deck.current = None
    restored = FlashcardDeck.from_state(deck.to_state())
    assert restored.deal().card.group in (1, 2)


def test_runs_saved_before_groups_still_load():
    state = FlashcardDeck([Card("a", "b"), Card("c", "d")]).to_state()
    state["answer_pool"] = state.pop("answer_pools")[""]  # the old shape
    for c in state["cards"].values():
        c.pop("group")
    deck = FlashcardDeck.from_state(state)
    assert set(deck.deal().options.values()) == {"b", "d"}


# --- through the app ----------------------------------------------------------------------

@pytest.fixture
def setup(app, client, clean_db):
    r = app.extensions["redis"]
    for key in r.scan_iter("quiz:*"):
        r.delete(key)
    client.get("/login/dev")
    with app.app_context():
        import_deck_data("caps", {"name": "Capitals", "cards": {"Ohio": "Columbus", "Texas": "Austin", "Utah": "Salt Lake City"}})
        import_deck_data("types", {"name": "Types", "cards": {"42": "int", "'x'": "str", "1.5": "float"}})
        return SimpleNamespace(user_id=User.query.one().id)


def _start(client, url, **form):
    r = client.post(url, data={"mode": "buttons", **form})
    assert r.status_code == 302, r.get_data(as_text=True)
    return re.search(r"/quizzes/run/([0-9a-f-]+)", r.headers["Location"]).group(1)


def _play(client, attempt_id, answers, miss_first=()):
    """Answer every card; miss each card in `miss_first` once."""
    missed = set()
    data = client.get(f"/api/quiz/{attempt_id}/card").get_json()
    while not data["done"]:
        card = data["card"]
        right = next(o["key"] for o in card["options"] if o["text"] == answers[card["question"]])
        key = right
        if card["question"] in miss_first and card["question"] not in missed:
            missed.add(card["question"])
            key = next(o["key"] for o in card["options"] if o["key"] != right)
        data = client.post(f"/api/quiz/{attempt_id}/answer", json={"answer": key}).get_json()
    return data


ANSWERS = {"Ohio": "Columbus", "Texas": "Austin", "Utah": "Salt Lake City", "42": "int", "'x'": "str", "1.5": "float"}


def _reviews(user_id):
    return {r.card.front: r for r in CardReview.query.filter_by(user_id=user_id)}


def test_a_run_schedules_each_card_from_its_first_answer(app, client, setup):
    _play(client, _start(client, "/quizzes/caps/start"), ANSWERS, miss_first={"Texas"})
    with app.app_context():
        reviews = _reviews(setup.user_id)
        assert set(reviews) == {"Ohio", "Texas", "Utah"}
        assert reviews["Ohio"].reps == 1 and _days(reviews["Ohio"]) == 1
        # Missed first, then right later in the same run: the retry doesn't count.
        assert reviews["Texas"].reps == 0 and reviews["Texas"].ease == pytest.approx(2.3)
        assert schedule.due_count(User.query.one(), datetime.utcnow() + timedelta(minutes=11)) == 1


def test_review_run_deals_due_cards_across_decks(app, client, setup):
    _play(client, _start(client, "/quizzes/caps/start"), ANSWERS)
    _play(client, _start(client, "/quizzes/types/start"), ANSWERS)
    with app.app_context():
        # Make two cards (one per deck) due.
        rows = _reviews(setup.user_id)
        for front in ("Ohio", "42"):
            rows[front].due_at = datetime.utcnow() - timedelta(hours=1)
        db.session.commit()

    html = client.get("/quizzes").get_data(as_text=True)
    assert "<strong>2</strong> cards due" in html

    attempt_id = _start(client, "/quizzes/review/start")
    assert "Review" in client.get(f"/quizzes/run/{attempt_id}").get_data(as_text=True)
    seen = set()
    data = client.get(f"/api/quiz/{attempt_id}/card").get_json()
    while not data["done"]:
        q = data["card"]["question"]
        seen.add(q)
        assert {o["text"] for o in data["card"]["options"]} == (
            {"Columbus", "Austin", "Salt Lake City"} if q == "Ohio" else {"int", "str", "float"})
        right = next(o["key"] for o in data["card"]["options"] if o["text"] == ANSWERS[q])
        data = client.post(f"/api/quiz/{attempt_id}/answer", json={"answer": right}).get_json()
    assert seen == {"Ohio", "42"}
    assert data["summary"]["accuracy"] == 1

    with app.app_context():
        rows = _reviews(setup.user_id)
        assert rows["Ohio"].reps == 2 and _days(rows["Ohio"]) == 3
        attempt = db.session.get(QuizAttempt, attempt_id)
        assert attempt.kind == "review" and attempt.deck_id is None and attempt.finished_at
        from routes.quiz import deck_history, decks_completed
        user = User.query.one()
        assert decks_completed(user) == 2  # review runs aren't decks
        assert deck_history(user)[Deck.query.filter_by(slug="caps").one().id]["answers"] == 4

    # Nothing due now: starting a review goes back to the panel.
    r = client.post("/quizzes/review/start", data={"mode": "buttons"})
    assert r.status_code == 302 and r.headers["Location"].endswith("/quizzes#review")
    assert "Nothing due right now" in client.get("/quizzes").get_data(as_text=True)


def test_retired_cards_and_hidden_decks_drop_out_of_review(app, client, setup):
    _play(client, _start(client, "/quizzes/caps/start"), ANSWERS)
    with app.app_context():
        user = User.query.one()
        for r in CardReview.query.all():
            r.due_at = datetime.utcnow() - timedelta(days=1)
        db.session.commit()
        assert schedule.due_count(user) == 3
        DeckCard.query.filter_by(front="Ohio").one().retired_at = datetime.utcnow()
        db.session.commit()
        assert schedule.due_count(user) == 2
        other = User(email="o@example.com", name="O"); db.session.add(other); db.session.flush()
        Deck.query.filter_by(slug="caps").one().owner_id = other.id  # no longer visible
        db.session.commit()
        assert schedule.due_count(user) == 0


def test_practice_and_dashboard_show_cards_due(app, client, setup):
    _play(client, _start(client, "/quizzes/caps/start"), ANSWERS)
    with app.app_context():
        CardReview.query.first().due_at = datetime.utcnow() - timedelta(minutes=1)
        db.session.commit()
    assert "<strong>1</strong> card due" in client.get("/practice").get_data(as_text=True)
    assert "Cards due for review" in client.get("/dashboard").get_data(as_text=True)
