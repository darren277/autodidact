"""Quiz pages and API: starting runs, answering, Redis-held state, summaries, access rules."""
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from database import db
from lib.quiz import runs
from lib.quiz.decks import import_deck_data, import_decks
from models.quiz import Deck, QuizAnswer, QuizAttempt
from models.user import User

DECKS = Path(__file__).parent.parent / "decks"


@pytest.fixture
def redis_client(app):
    r = app.extensions["redis"]
    for key in r.scan_iter("quiz:*"):
        r.delete(key)
    return r


@pytest.fixture
def setup(app, client, clean_db, redis_client):
    client.get("/login/dev")
    with app.app_context():
        import_decks(DECKS)
        import_deck_data("pairs3", {"name": "Three Pairs", "cards": {"one": "1", "two": "2", "three": "3"}})
        return SimpleNamespace(user_id=User.query.one().id, r=redis_client)


def _start(client, slug, mode="buttons", repeats=1):
    r = client.post(f"/quizzes/{slug}/start", data={"mode": mode, "repeats": repeats})
    assert r.status_code == 302, r.get_data(as_text=True)
    attempt_id = re.search(r"/quizzes/run/([0-9a-f-]+)", r.headers["Location"]).group(1)
    return attempt_id


def _answer(client, attempt_id, answer):
    return client.post(f"/api/quiz/{attempt_id}/answer", json={"answer": answer, "response_ms": 900})


def test_index_lists_shared_and_own_decks_only(app, client, setup):
    with app.app_context():
        other = User(email="other@example.com", name="Other")
        db.session.add(other); db.session.flush()
        db.session.add(Deck(slug="private", name="Someone Else's", kind="pairs", owner_id=other.id))
        db.session.add(Deck(slug="mine", name="My Own Deck", kind="pairs", owner_id=setup.user_id))
        db.session.commit()
    html = client.get("/quizzes").get_data(as_text=True)
    assert "State Capitals" in html and "My Own Deck" in html
    assert "Someone Else" not in html
    assert client.post("/quizzes/private/start", data={"mode": "buttons"}).status_code == 404


def test_pairs_run_end_to_end(app, client, setup):
    attempt_id = _start(client, "pairs3")
    assert setup.r.exists(f"quiz:run:{attempt_id}")
    assert "Three Pairs" in client.get(f"/quizzes/run/{attempt_id}").get_data(as_text=True)

    answers = {"one": "1", "two": "2", "three": "3"}
    data = client.get(f"/api/quiz/{attempt_id}/card").get_json()
    assert client.get(f"/api/quiz/{attempt_id}/card").get_json()["card"] == data["card"]  # stable until answered

    # Miss the first card once: it's re-queued and shows up in the summary.
    first = data["card"]
    right_key = next(o["key"] for o in first["options"] if o["text"] == answers[first["question"]])
    wrong_key = next(o["key"] for o in first["options"] if o["key"] != right_key)
    data = _answer(client, attempt_id, wrong_key).get_json()
    assert data["result"]["correct"] is False and data["stats"]["total_cards_in_deck"] == 4

    while not data["done"]:
        card = data["card"]
        key = next(o["key"] for o in card["options"] if o["text"] == answers[card["question"]])
        data = _answer(client, attempt_id, key).get_json()

    s = data["summary"]
    # A missed card stays in the deck *and* gets a copy, so it must be answered right twice.
    assert (s["answers"], s["correct"]) == (5, 4)
    assert s["missed"] == [{"question": first["question"], "answer": answers[first["question"]], "explanation": ""}]
    with app.app_context():
        attempt = db.session.get(QuizAttempt, __import__("uuid").UUID(attempt_id))
        assert attempt.finished_at is not None
        assert [a.correct for a in QuizAnswer.query.order_by(QuizAnswer.id)] == [False, True, True, True, True]
        assert all(a.response_ms == 900 and a.card_id for a in QuizAnswer.query)
    assert not setup.r.exists(f"quiz:run:{attempt_id}")  # cleaned up when finished

    # A finished run still shows its summary, and can't be answered again.
    again = client.get(f"/api/quiz/{attempt_id}/card").get_json()
    assert again["done"] and again["summary"]["correct"] == 4
    assert _answer(client, attempt_id, "A").status_code == 409

    html = client.get("/quizzes").get_data(as_text=True)
    assert "80% of 5 answers correct" in html


def test_typed_answers_and_multi_answer_questions(client, setup):
    attempt_id = _start(client, "sample_questions", mode="textbox")
    import json
    key = {c["question"]: c["correct"] for c in json.loads((DECKS / "sample_questions.json").read_text())["cards"]}
    data = client.get(f"/api/quiz/{attempt_id}/card").get_json()
    while not data["done"]:
        card = data["card"]
        correct = key[card["question"]]
        if card["multi"]:
            answer = correct
        else:  # typed: the answer text rather than the letter
            answer = next(o["text"] for o in card["options"] if o["key"] == correct[0]).upper()
        data = _answer(client, attempt_id, answer).get_json()
        assert data["result"]["correct"], data["result"]
    assert data["summary"]["accuracy"] == 1


def test_expired_run(client, setup):
    attempt_id = _start(client, "pairs3")
    setup.r.delete(f"quiz:run:{attempt_id}")
    r = client.get(f"/api/quiz/{attempt_id}/card")
    assert r.status_code == 409 and r.get_json()["expired"] is True
    assert "Three Pairs" not in client.get("/quizzes").get_data(as_text=True).split("<h2>Decks</h2>")[0]


def test_unfinished_runs_can_be_continued(client, setup):
    attempt_id = _start(client, "pairs3")
    client.get(f"/api/quiz/{attempt_id}/card")
    html = client.get("/quizzes").get_data(as_text=True)
    assert f"/quizzes/run/{attempt_id}" in html and "Continue" in html


def test_cannot_touch_someone_elses_run(app, client, setup):
    attempt_id = _start(client, "pairs3")
    with app.app_context():
        other = User(email="other@example.com", name="Other")
        db.session.add(other); db.session.flush()
        attempt = db.session.get(QuizAttempt, __import__("uuid").UUID(attempt_id))
        attempt.user_id = other.id
        db.session.commit()
    assert client.get(f"/quizzes/run/{attempt_id}").status_code == 404
    assert client.get(f"/api/quiz/{attempt_id}/card").status_code == 404
    assert _answer(client, attempt_id, "A").status_code == 404


def test_concurrent_submit_is_rejected_while_locked(client, setup):
    attempt_id = _start(client, "pairs3")
    client.get(f"/api/quiz/{attempt_id}/card")
    lock = setup.r.lock(f"quiz:lock:{attempt_id}", timeout=10)
    assert lock.acquire()
    try:
        import lib.quiz.runs as runs_module
        original = runs_module.locked
        runs_module_locked_fast = lambda r, a, wait_seconds=0.2: original(r, a, wait_seconds)
        runs_module.locked = runs_module_locked_fast
        try:
            r = _answer(client, attempt_id, "A")
        finally:
            runs_module.locked = original
        assert r.status_code == 409 and "Busy" in r.get_json()["error"]
    finally:
        lock.release()
    with client.application.app_context():
        assert QuizAnswer.query.count() == 0  # nothing recorded twice (or at all)


def test_state_lives_in_redis_not_in_the_process(app, client, setup):
    """What lets several gunicorn workers share a run: rebuild the engine from Redis each time."""
    attempt_id = _start(client, "pairs3")
    card = client.get(f"/api/quiz/{attempt_id}/card").get_json()["card"]
    saved = runs.load(setup.r, attempt_id)
    assert saved.current is not None and saved.current.card.front == card["question"]


def test_bad_mode_and_empty_deck(app, client, setup):
    assert client.post("/quizzes/pairs3/start", data={"mode": "nope"}).status_code == 400
    with app.app_context():
        import_deck_data("empty", {"cards": {}})
    assert client.post("/quizzes/empty/start", data={"mode": "buttons"}).status_code == 400
