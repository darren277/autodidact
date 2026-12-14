"""Generated quizzes: cleaning model output, and the teacher's draft → publish flow (model faked)."""
import json
from types import SimpleNamespace

import pytest

from database import db
from lib.quiz import generate
from lib.quiz.generate import GenerationError, clean
from models.lessons import Course, Lesson, Module
from models.quiz import Deck, DeckCard, QuizAnswer
from models.user import User


def _q(question, correct=("A",), **choices):
    base = {"A": "alpha", "B": "beta", "C": "gamma", "D": "delta"}
    base.update(choices)
    return {"question": question, "choices": base, "correct": list(correct), "explanation": "Because."}


# --- cleaning --------------------------------------------------------------------------

def test_clean_drops_bad_and_duplicate_questions():
    raw = [
        _q("What is  a variable?"),
        _q("what is a variable?"),                      # duplicate (normalised)
        _q("Already there"),                            # in `avoid`
        _q("No answer", correct=()),
        _q("Same options", B="alpha"),
        {"question": "Missing choices", "correct": ["A"]},
        _q("Two right", correct=("A", "C")),
    ]
    out = clean(raw, avoid=["Already there"])
    assert [q.question for q in out] == ["What is a variable?", "Select all that apply: Two right"]
    assert out[1].correct == ["A", "C"]


def test_lesson_text_and_too_short_lessons():
    lesson = SimpleNamespace(title="Loops", module=SimpleNamespace(title="Basics"), overview="",
                             content="for x in range(3): print(x)\n" * 20, examples=None, exercises="",
                             get_learning_objectives=lambda: ["Write a for loop"])
    text = generate.lesson_text(lesson)
    assert text.startswith("Lesson: Loops\n\nModule: Basics") and "- Write a for loop" in text
    lesson.content = "tiny"
    with pytest.raises(GenerationError, match="enough content"):
        generate.generate_questions(lesson, api_key="k", model="m", client=object())


# --- a fake OpenAI client ---------------------------------------------------------------

class FakeResponses:
    def __init__(self, batches=None, error=None):
        self.batches = list(batches or [])
        self.error = error
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        questions = self.batches.pop(0)
        return SimpleNamespace(status="completed", output=[], output_text=json.dumps({"questions": questions}))


class FakeClient:
    def __init__(self, **kw):
        self.responses = FakeResponses(**kw)


def test_request_shape_and_api_errors():
    lesson = SimpleNamespace(title="L", module=None, overview="", content="x " * 200, examples="", exercises="",
                             get_learning_objectives=lambda: [])
    client = FakeClient(batches=[[_q("Q1?"), _q("Q2?"), _q("Q3?"), _q("Q4?")]])
    out = generate.generate_questions(lesson, 3, api_key="k", model="gpt-x", reasoning_effort="low",
                                      avoid=["Old one?"], client=client)
    assert len(out) == 3  # trimmed to the count asked for
    call = client.responses.calls[0]
    assert call["store"] is False and call["model"] == "gpt-x" and call["reasoning"] == {"effort": "low"}
    assert call["text"]["format"]["type"] == "json_schema" and call["text"]["format"]["strict"] is True
    assert "Write 3 questions" in call["input"] and "- Old one?" in call["input"]

    err = Exception("bad key"); err.status_code = 401
    with pytest.raises(GenerationError, match="rejected the API key"):
        generate.generate_questions(lesson, api_key="k", model="m", client=FakeClient(error=err))


# --- the teacher flow -------------------------------------------------------------------

LESSON_CONTENT = "Variables hold values. Python infers types: int, float, str, bool. " * 10


@pytest.fixture
def env(app, client, clean_db, monkeypatch):
    client.get("/login/dev")
    with app.app_context():
        c = Course(title="Python"); db.session.add(c); db.session.flush()
        m = Module(title="Basics", course_id=c.id); db.session.add(m); db.session.flush()
        lesson = Lesson(title="Variables", module_id=m.id, content=LESSON_CONTENT)
        db.session.add(lesson); db.session.commit()
        ids = SimpleNamespace(lesson=lesson.id, module=m.id, user=User.query.one().id)

    fake = FakeClient(batches=[
        [_q("What does int hold?"), _q("Which is a float?", correct=("B",)), _q("Is str text?")],
        [_q("What does int hold?"), _q("Which is a bool?", correct=("D",))],  # one repeat
    ])
    monkeypatch.setattr("lib.generation.client.OpenAI", lambda **kwargs: fake)
    monkeypatch.setattr("utils.api_key_manager.get_user_api_key", lambda sub: "sk-test")
    ids.fake = fake
    return ids


def _teacher(client, on=True):
    with client.session_transaction() as s:
        s["user"] = {**s["user"], "mode": "teacher" if on else "student"}


def _generate(client, lesson_id, count=3):
    return client.post(f"/lessons/{lesson_id}/quizzes/generate", data={"count": count})


def test_students_cannot_generate(client, env):
    _teacher(client, False)
    assert _generate(client, env.lesson).status_code == 403


def test_missing_api_key_is_explained(app, client, env, monkeypatch):
    monkeypatch.setattr("utils.api_key_manager.get_user_api_key", lambda sub: None)
    _teacher(client)
    r = _generate(client, env.lesson)
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/view_lesson/{env.lesson}")
    html = client.get(f"/view_lesson/{env.lesson}").get_data(as_text=True)
    assert "Add your OpenAI API key in Settings" in html
    with app.app_context():
        assert Deck.query.count() == 0


def test_generate_review_and_publish(app, client, env):
    _teacher(client)
    r = _generate(client, env.lesson)
    assert r.status_code == 302 and "/edit" in r.headers["Location"]
    with app.app_context():
        deck = Deck.query.one()
        assert (deck.status, deck.source, deck.owner_id) == ("draft", "generated", env.user)
        assert (deck.lesson_id, deck.module_id, deck.kind) == (env.lesson, env.module, "questions")
        assert [c.front for c in deck.cards] == ["What does int hold?", "Which is a float?", "Is str text?"]
        slug, card_id = deck.slug, deck.cards[0].id

    editor = client.get(f"/quizzes/{slug}/edit").get_data(as_text=True)
    assert "Generated 3 questions" in editor and "Draft: only you can see it" in editor
    assert "Review draft" in client.get(f"/view_lesson/{env.lesson}").get_data(as_text=True)

    # Someone else doesn't see the draft.
    with app.app_context():
        other = User(email="s@example.com", name="S"); db.session.add(other); db.session.commit()
        from routes.quiz import visible_decks
        assert visible_decks(other).count() == 0

    # Edit a question: validation, then a good save.
    bad = client.post(f"/quizzes/{slug}/cards/{card_id}", data={
        "question": "Q", "choice_A": "a", "choice_B": "b", "choice_C": "c", "choice_D": "d"})
    assert bad.status_code == 302
    assert "Mark at least one option" in client.get(f"/quizzes/{slug}/edit").get_data(as_text=True)
    dupe = client.post(f"/quizzes/{slug}/cards/{card_id}", data={
        "question": "is STR text?", "choice_A": "a", "choice_B": "b", "choice_C": "c", "choice_D": "d", "correct": "A"})
    assert "already has that text" in client.get(f"/quizzes/{slug}/edit").get_data(as_text=True)
    client.post(f"/quizzes/{slug}/cards/{card_id}", data={
        "question": "What kind of value does int hold?", "choice_A": "Whole numbers", "choice_B": "Text",
        "choice_C": "Decimals", "choice_D": "True/False", "correct": ["A"], "explanation": "Integers."})
    with app.app_context():
        card = db.session.get(DeckCard, card_id)
        assert card.front == "What kind of value does int hold?" and card.choices["A"] == "Whole numbers"
        assert card.correct == ["A"] and card.explanation == "Integers."

    # More questions: the model is told what's already there, and repeats are skipped.
    client.post(f"/quizzes/{slug}/generate", data={"count": 3})
    assert "- Is str text?" in env.fake.responses.calls[1]["input"]
    with app.app_context():
        assert len(Deck.query.one().active_cards()) == 5  # the repeat matched the old text, so it's new now

    # Remove one (never answered: deleted outright).
    client.post(f"/quizzes/{slug}/cards/{card_id}/remove")
    with app.app_context():
        assert db.session.get(DeckCard, card_id) is None

    # Publish: shared with everyone, still editable by teachers, no longer deletable.
    client.post(f"/quizzes/{slug}/publish")
    with app.app_context():
        deck = Deck.query.one()
        assert (deck.status, deck.owner_id) == ("published", None)
        from routes.quiz import visible_decks
        assert visible_decks(User.query.filter_by(email="s@example.com").one()).count() == 1
    assert client.get(f"/quizzes/{slug}/edit").status_code == 200
    assert client.post(f"/quizzes/{slug}/delete").status_code == 400
    _teacher(client, False)
    assert client.get(f"/quizzes/{slug}/edit").status_code == 403


def test_removing_an_answered_question_retires_it(app, client, env):
    _teacher(client)
    _generate(client, env.lesson)
    with app.app_context():
        deck = Deck.query.one()
        slug, card_id = deck.slug, deck.cards[0].id
    import re
    r = client.post(f"/quizzes/{slug}/start", data={"mode": "buttons"})
    attempt_id = re.search(r"/quizzes/run/([0-9a-f-]+)", r.headers["Location"]).group(1)
    client.get(f"/api/quiz/{attempt_id}/card")
    client.post(f"/api/quiz/{attempt_id}/answer", json={"answer": "A"})
    with app.app_context():
        answered_id = QuizAnswer.query.one().card_id
    client.post(f"/quizzes/{slug}/cards/{answered_id}/remove")
    with app.app_context():
        card = db.session.get(DeckCard, answered_id)
        assert card is not None and card.retired_at is not None


def test_drafts_can_be_deleted_and_json_decks_are_not_editable(app, client, env):
    _teacher(client)
    _generate(client, env.lesson)
    with app.app_context():
        slug = Deck.query.one().slug
        from lib.quiz.decks import import_deck_data
        import_deck_data("caps", {"cards": {"Ohio": "Columbus"}})
    assert client.get("/quizzes/caps/edit").status_code == 404
    r = client.post(f"/quizzes/{slug}/delete")
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/view_lesson/{env.lesson}")
    with app.app_context():
        assert Deck.query.filter_by(slug=slug).first() is None


def test_malformed_questions_are_not_stringified():
    bad = [_q(None), _q("Bad choice", A=None), _q("Bad explanation") | {"explanation": {}},
           _q("Bad answer") | {"correct": "A"}]
    assert [q.question for q in clean(bad + [_q("Good?")])] == ["Good?"]


def test_failed_generation_never_creates_a_deck(app, client, env):
    _teacher(client)
    env.fake.responses.batches = ["not an array"]
    assert _generate(client, env.lesson).status_code == 302
    with app.app_context():
        assert Deck.query.count() == 0
    assert len(env.fake.responses.calls) == 1


def test_focus_and_card_edit_are_scoped_to_lesson(app, client, env):
    from models.curriculum import LearningObjective

    _teacher(client)
    with app.app_context():
        target = LearningObjective(lesson_id=env.lesson, statement="Classify values", blooms_level="apply",
                                   acceptance_criteria="Read three expressions")
        foreign = LearningObjective(lesson=Lesson(title="Other", module_id=env.module), statement="Other skill")
        db.session.add_all([target, foreign])
        db.session.commit()
        focus, outside = target.id, foreign.id
    url = f"/lessons/{env.lesson}/quizzes/generate"
    client.post(url, data={"objective_id": outside})
    assert not env.fake.responses.calls
    client.post(url, data={"objective_id": focus})
    prompt = env.fake.responses.calls[0]["input"]
    assert "Classify values" in prompt and "Read three expressions" in prompt
    with app.app_context():
        deck = Deck.query.one()
        assert {c.objective_id for c in deck.cards} == {focus}
        slug, ident = deck.slug, deck.cards[0].id
    path = f"/quizzes/{slug}/cards/{ident}"
    assert client.post(path + "/suggest", json={"objective_id": outside}).status_code == 400
    assert client.post(f"/api/generation/lessons/{env.lesson}/objective",
                       json={"objective_id": outside}).status_code == 404
    data = dict(question="Revised?", choice_A="a", choice_B="b", choice_C="c", choice_D="d", correct="B")
    client.post(path, data={**data, "objective_id": outside})
    with app.app_context():
        assert db.session.get(DeckCard, ident).front != "Revised?"
    client.post(path, data={**data, "objective_id": ""})
    client.post(f"/quizzes/{slug}/generate", data={"objective_id": focus})
    with app.app_context():
        assert db.session.get(DeckCard, ident).objective_id is None
        assert Deck.query.one().cards[-1].objective_id == focus
    _teacher(client, False)
    assert client.post(path + "/suggest", json={}).status_code == 403
    assert client.post(f"/api/generation/lessons/{env.lesson}/objective", json={}).status_code == 403


def test_answered_replacement_keeps_old_attempt_and_starts_new_card(app, client, env):
    from models.quiz import CardReview

    _teacher(client)
    _generate(client, env.lesson)
    with app.app_context():
        slug = Deck.query.one().slug
    start = client.post(f"/quizzes/{slug}/start", data={"mode": "buttons"})
    attempt = start.headers["Location"].split("/")[-1]
    client.get(f"/api/quiz/{attempt}/card")
    client.post(f"/api/quiz/{attempt}/answer", json={"answer": "A"})
    with app.app_context():
        old_id = QuizAnswer.query.one().card_id
        old = db.session.get(DeckCard, old_id)
        position, front = old.position, old.front
    client.post(f"/quizzes/{slug}/cards/{old_id}", data=dict(
        question="New skill?", choice_A="a", choice_B="b", choice_C="c", choice_D="d", correct="C", replace_card="1"))
    with app.app_context():
        old = db.session.get(DeckCard, old_id)
        new = DeckCard.query.filter_by(front="New skill?").one()
        assert old.retired_at and old.front == front and new.id != old_id
        assert new.position == position and len(Deck.query.one().active_cards()) == 3
        assert QuizAnswer.query.one().card_id == old_id
        assert CardReview.query.filter_by(card_id=new.id).count() == 0


def test_module_focus_uses_the_objectives_own_lesson(app, client, env):
    from models.curriculum import LearningObjective

    _teacher(client)
    with app.app_context():
        second = Lesson(title="Logic", module_id=env.module, content="True and False are Boolean constants. " * 12)
        objective = LearningObjective(lesson=second, statement="Evaluate Boolean expressions", blooms_level="apply")
        deck = Deck(slug="exam-focus", name="Exam", module_id=env.module, kind="questions",
                    owner_id=env.user, source="manual", status="draft")
        db.session.add_all([objective, deck])
        db.session.commit()
        selected = objective.id
    client.post("/quizzes/exam-focus/generate", data={"objective_id": selected})
    prompt = env.fake.responses.calls[0]["input"]
    assert "Boolean constants" in prompt and "Variables hold values" not in prompt
    with app.app_context():
        assert {card.objective_id for card in DeckCard.query.all()} == {selected}
    page = client.get("/quizzes/exam-focus/edit")
    assert b"Evaluate Boolean expressions" in page.data
