"""Tour checkpoints belong to the signed-in account and active mode."""
from models.user import TourProgress, User
from database import db


def test_tour_progress(app, client, clean_db):
    url = "/api/onboarding/progress"
    data = dict(key="navigation.student.v1", status="paused", step="curricula")
    assert client.post(url, json=data).status_code == 401
    client.get("/login/dev")
    for invalid in (None, [], {**data, "step": []}, {**data, "status": "unknown"},
                    {**data, "key": "navigation.teacher.v1"}):
        assert client.post(url, json=invalid).status_code == 400
    assert client.post(url, json=data).status_code == 200
    assert client.post(url, json={**data, "status": "skipped"}).status_code == 200
    with app.app_context():
        first = User.query.one()
        assert TourProgress.query.one().user_id == first.id
        other = User(email="other@example.org", name="Other", sub="other")
        db.session.add(other)
        db.session.commit()
        other_id = str(other.id)
    with client.session_transaction() as session:
        session["_user_id"] = other_id
    assert client.post(url, json={**data, "status": "completed"}).status_code == 200
    with app.app_context():
        records = TourProgress.query.all()
        assert len(records) == 2
        assert {row.status for row in records} == {"skipped", "completed"}


def test_contextual_tour_registry(app):
    from lib.edu.tours import NAVIGATION, PAGES, for_page, lookup

    assert PAGES.keys() <= app.view_functions.keys()
    for endpoint, modes in PAGES.items():
        for mode, tour in modes.items():
            assert for_page(endpoint, mode) == lookup(tour.key, mode) == tour
            assert len({step.id for step in tour.steps}) == len(tour.steps)
            assert lookup(tour.key, "teacher" if mode == "student" else "student") is None
    assert for_page("create_course", "student") == NAVIGATION["student"]
    assert for_page("edit_course", "teacher") == for_page("create_course", "teacher")
