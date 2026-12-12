"""Quizzes in the rest of the app: decks attached to modules/lessons, and the pages that offer them."""
from types import SimpleNamespace

import pytest

from database import db
from lib.quiz.decks import import_deck_data
from models.lessons import Course, Lesson, Module, UserProgress
from models.quiz import Deck, QuizAttempt
from models.user import User


@pytest.fixture
def course(app, clean_db):
    with app.app_context():
        c = Course(title="Python")
        db.session.add(c); db.session.flush()
        basics = Module(title="Python Basics", course_id=c.id, order=1)
        more = Module(title="More Python", course_id=c.id, order=2)
        db.session.add_all([basics, more]); db.session.flush()
        types = Lesson(title="Variables and Data Types", module_id=basics.id, order=1, content="x")
        loops = Lesson(title="Loops", module_id=basics.id, order=2, content="x")
        loops2 = Lesson(title="Loops", module_id=more.id, order=1, content="x")
        db.session.add_all([types, loops, loops2]); db.session.commit()
        return SimpleNamespace(basics=basics.id, more=more.id, types=types.id, loops=loops.id, loops2=loops2.id)


def _deck(slug):
    return Deck.query.filter_by(slug=slug).one()


# --- attaching decks on import --------------------------------------------------------

def test_attach_by_module_and_lesson_titles(app, course):
    with app.app_context():
        r = import_deck_data("m", {"module": "python basics", "cards": {"a": "b"}})
        assert r.warnings == [] and (_deck("m").module_id, _deck("m").lesson_id) == (course.basics, None)

        # A lesson implies its module.
        r = import_deck_data("l", {"lesson": "Variables and Data Types", "cards": {"a": "b"}})
        assert r.warnings == [] and (_deck("l").module_id, _deck("l").lesson_id) == (course.basics, course.types)


def test_ambiguous_lesson_is_narrowed_by_module(app, course):
    with app.app_context():
        r = import_deck_data("amb", {"lesson": "Loops", "cards": {"a": "b"}})
        assert _deck("amb").lesson_id is None and any("ambiguous" in w for w in r.warnings)

        r = import_deck_data("amb", {"module": "More Python", "lesson": "Loops", "cards": {"a": "b"}})
        assert r.warnings == [] and (_deck("amb").module_id, _deck("amb").lesson_id) == (course.more, course.loops2)


def test_unknown_titles_warn_and_reimport_without_them_detaches(app, course):
    with app.app_context():
        r = import_deck_data("x", {"module": "Nope", "lesson": "Nada", "cards": {"a": "b"}})
        assert _deck("x").module_id is None and _deck("x").lesson_id is None
        assert any("no match" in w for w in r.warnings)

        import_deck_data("x", {"lesson": "Variables and Data Types", "cards": {"a": "b"}})
        assert _deck("x").lesson_id == course.types
        import_deck_data("x", {"cards": {"a": "b"}})  # the file no longer names one
        assert _deck("x").lesson_id is None and _deck("x").module_id is None


# --- pages ------------------------------------------------------------------------------

@pytest.fixture
def decks(app, client, course):
    client.get("/login/dev")
    with app.app_context():
        import_deck_data("mod_deck", {"name": "Module Review", "module": "Python Basics", "cards": {"a": "b", "c": "d"}})
        import_deck_data("lesson_deck", {"name": "Types Drill", "lesson": "Variables and Data Types",
                                         "cards": {"1": "int", "'1'": "str"}})
        import_deck_data("other_deck", {"name": "Unrelated Deck", "module": "More Python", "cards": {"x": "y"}})
        return SimpleNamespace(user_id=User.query.one().id)


def test_module_complete_page_offers_its_decks(app, client, course, decks):
    with app.app_context():
        db.session.add(UserProgress(user_id=decks.user_id, lesson_id=course.types, is_completed=True))
        db.session.commit()
    html = client.get(f"/module_complete/{course.basics}").get_data(as_text=True)
    assert "Module Review" in html and "Types Drill" in html  # module deck + its lesson's deck
    assert "Unrelated Deck" not in html
    assert "1 of 2 lessons" in html
    assert "/quizzes/mod_deck/start" in html

    empty = client.get(f"/module_complete/{course.more}?x=1")
    assert empty.status_code == 200
    assert client.get("/module_complete/99999").status_code == 404


def test_module_view_take_quiz_links_to_wrapup(client, course, decks):
    html = client.get(f"/module/{course.basics}").get_data(as_text=True)
    assert f'href="/module_complete/{course.basics}"' in html


def test_lesson_page_shows_only_its_own_decks(client, course, decks):
    html = client.get(f"/view_lesson/{course.types}").get_data(as_text=True)
    assert "Types Drill" in html and "/quizzes/lesson_deck/start" in html
    assert "Module Review" not in html
    assert "Quiz yourself" not in client.get(f"/view_lesson/{course.loops}").get_data(as_text=True)


def test_practice_suggests_decks_for_studied_lessons(app, client, course, decks):
    html = client.get("/practice").get_data(as_text=True)
    assert "Quiz yourself" in html and "Decks for the lessons you study" in html  # fallback suggestions

    with app.app_context():
        db.session.add(UserProgress(user_id=decks.user_id, lesson_id=course.types, percentage_completed=40))
        db.session.commit()
    html = client.get("/practice").get_data(as_text=True)
    assert "Types Drill" in html and "Module Review" in html and "Unrelated Deck" not in html
    assert "Decks for the lessons you study" not in html


def test_dashboard_counts_finished_decks(app, client, decks):
    from datetime import datetime, timezone
    with app.app_context():
        for slug, finished in [("mod_deck", True), ("mod_deck", True), ("lesson_deck", False)]:
            db.session.add(QuizAttempt(deck_id=_deck(slug).id, user_id=decks.user_id, mode="buttons",
                                       finished_at=datetime.now(timezone.utc) if finished else None))
        db.session.commit()
        from routes.quiz import decks_completed
        assert decks_completed(User.query.one()) == 1
    assert client.get("/dashboard").status_code == 200
