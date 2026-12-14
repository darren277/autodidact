"""Mastery from spaced-repetition state: the recall curve, grouping by subject / objective / course, the API."""
import math
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from database import db
from lib.edu import mastery as M
from models.curriculum import LearningObjective
from models.lessons import Course, Lesson, Module
from models.quiz import CardReview, Deck, DeckCard, front_key
from models.user import User

NOW = datetime(2026, 6, 1, 12, 0)


def rev(days_ago, interval, reps=2):
    return SimpleNamespace(last_reviewed_at=NOW - timedelta(days=days_ago), interval_days=interval, reps=reps)


def test_recall_curve():
    assert M.recall(None, NOW) == 0
    assert M.recall(rev(1, 3, reps=0), NOW) == 0                       # last answer wrong
    assert M.recall(rev(0, 3), NOW) == pytest.approx(1.0)
    assert M.recall(rev(3, 3), NOW) == pytest.approx(0.9)               # due today
    assert M.recall(rev(6, 3), NOW) == pytest.approx(0.81)              # overdue: keeps falling
    assert M.recall(rev(3, 30), NOW) > M.recall(rev(3, 3), NOW)         # longer interval, slower forgetting
    assert M.recall(rev(1, 0), NOW) == pytest.approx(0.9 ** 4)          # interval floor of 6 hours


def test_ancestors():
    assert M._ancestors("2.3.5.3") == ["2.3.5.3", "2.3.5", "2.3", "2"]
    assert M._ancestors("ANTH 101") == ["ANTH 101"]


@pytest.fixture
def world(app, client, clean_db):
    client.get("/login/dev")
    with app.app_context():
        user = User.query.one()
        other = User(email="other@example.com", name="Other", sub="other-sub")
        db.session.add(other)
        course = Course(title="Cognition", subject_code="2.3.5.3")
        db.session.add(course)
        db.session.flush()
        module = Module(title="Memory", course_id=course.id)
        db.session.add(module)
        db.session.flush()
        lesson = Lesson(title="Forgetting", module_id=module.id)
        db.session.add(lesson)
        db.session.flush()
        obj = LearningObjective(lesson_id=lesson.id, statement="Explain the forgetting curve", blooms_level="understand")
        db.session.add(obj)
        db.session.flush()

        def deck(slug, **kw):
            d = Deck(slug=slug, name=slug, kind="pairs", **kw)
            db.session.add(d)
            db.session.flush()
            return d

        def card(d, front, objective=None):
            c = DeckCard(deck_id=d.id, front=front, front_key=front_key(front), back="x", objective_id=objective)
            db.session.add(c)
            db.session.flush()
            return c

        lesson_deck = deck("lesson-deck", lesson_id=lesson.id)                  # course code via the lesson
        own_code = deck("own-code", module_id=module.id, subject_code="2.3.6")   # deck code overrides the course's
        loose = deck("loose")                                                    # no code, no course
        draft = deck("someone-elses-draft", owner_id=other.id, status="draft", subject_code="2.3.5.3")
        a, b = card(lesson_deck, "a", obj.id), card(lesson_deck, "b", obj.id)
        c = card(own_code, "c")
        card(loose, "d")
        card(draft, "e")
        retired = card(lesson_deck, "f")
        retired.retired_at = NOW
        now = datetime.utcnow()
        db.session.add_all([
            CardReview(user_id=user.id, card_id=a.id, due_at=now + timedelta(days=3), interval_days=3, ease=2.5,
                       reps=2, lapses=0, last_reviewed_at=now),
            CardReview(user_id=user.id, card_id=c.id, due_at=now - timedelta(days=1), interval_days=1, ease=2.5,
                       reps=1, lapses=0, last_reviewed_at=now - timedelta(days=2)),
        ])
        db.session.commit()
        return SimpleNamespace(user_id=user.id, course_id=course.id, objective_id=obj.id)


def test_groups(app, world):
    with app.app_context():
        out = M.mastery(db.session.get(User, world.user_id))
    s = out["subjects"]
    # 2.3.5.3: cards a (recall ~1) and b (unseen, 0); the other user's draft doesn't count, nor the retired card
    assert s["2.3.5.3"]["cards"] == 2 and s["2.3.5.3"]["mastery"] == pytest.approx(0.5, abs=1e-3)
    assert s["2.3.5.3"]["direct"] and not s["2.3.5"]["direct"]
    assert s["2.3.6"]["mastery"] == pytest.approx(0.81, abs=1e-3) and s["2.3.6"]["due"] == 1
    assert s["2.3"]["cards"] == 3 and s["2"]["seen"] == 2                # rolled up
    assert set(s) == {"2.3.5.3", "2.3.5", "2.3.6", "2.3", "2"}
    o = out["objectives"][str(world.objective_id)]
    assert o["cards"] == 2 and o["statement"].startswith("Explain") and o["blooms_level"] == "understand"
    co = out["courses"][str(world.course_id)]
    assert co["cards"] == 3 and co["subject_code"] == "2.3.5.3"


def test_api(app, client, world, monkeypatch):
    body = client.get("/api/mastery").get_json()
    assert body["user"] == "devuser@example.com" and "2.3.5.3" in body["subjects"]

    anon = app.test_client()
    assert anon.get("/api/mastery").status_code == 401
    import routes.mastery as R
    monkeypatch.setattr(R, "MASTERY_API_TOKENS", "s3cret:DevUser@example.com, other:other@example.com")
    assert anon.get("/api/mastery", headers={"Authorization": "Bearer wrong"}).status_code == 401
    r = anon.get("/api/mastery", headers={"Authorization": "Bearer s3cret"})
    assert r.status_code == 200 and r.get_json()["user"] == "devuser@example.com"
    theirs = anon.get("/api/mastery", headers={"Authorization": "Bearer other"}).get_json()
    assert theirs["user"] == "other@example.com"
    assert theirs["subjects"]["2.3.5.3"]["cards"] == 3        # shared cards + their own draft, none answered
    assert all(v["mastery"] == 0 for v in theirs["subjects"].values())


def test_subject_code_in_forms_and_imports(app, client, world):
    from lib.quiz.decks import import_deck_data
    with app.app_context():
        import_deck_data("imp", {"name": "Imp", "subject_code": " 2.1 ", "cards": {"q": "a"}})
        assert Deck.query.filter_by(slug="imp").one().subject_code == "2.1"
        import_deck_data("imp", {"name": "Imp", "cards": {"q": "a"}})            # absent: kept
        assert Deck.query.filter_by(slug="imp").one().subject_code == "2.1"
        import_deck_data("imp", {"name": "Imp", "subject_code": "", "cards": {"q": "a"}})
        assert Deck.query.filter_by(slug="imp").one().subject_code is None
        assert db.session.get(Course, world.course_id).json()["subject_code"] == "2.3.5.3"


def test_course_and_deck_forms_save_the_code(app, client, world):
    r = client.post("/create_course", data={"title": "Memory 2", "subject_code": " 2.3.5.4 "})
    assert r.status_code in (200, 302)
    with app.app_context():
        assert Course.query.filter_by(title="Memory 2").one().subject_code == "2.3.5.4"
        d = Deck.query.filter_by(slug="loose").one()
        d.owner_id, d.source = world.user_id, "manual"                     # editable by the dev user
        db.session.commit()
    with client.session_transaction() as s:
        s["user"] = {**s["user"], "mode": "teacher"}
    r = client.post("/quizzes/loose/edit", data={"name": "Loose", "description": "", "subject_code": "9.9"})
    with app.app_context():
        assert Deck.query.filter_by(slug="loose").one().subject_code == "9.9", r.status_code
