"""Isolated API tests. Production serializes conflicting writes with a PostgreSQL row lock."""
import pytest
from flask import Flask

from database import db
from models.lessons import Course, Module, Lesson, VideoNote
from models.user import User
from routes.video_notes import bp

pytestmark = pytest.mark.integration

URL = "/api/lessons/1/video-notes?video=" + "a" * 64


@pytest.fixture
def viewer():
    app = Flask(__name__)
    app.config.update(SECRET_KEY="test", SQLALCHEMY_DATABASE_URI="sqlite://", TESTING=True)
    db.init_app(app)
    app.register_blueprint(bp)
    with app.app_context():
        for model in (User, Course, Module, Lesson, VideoNote):
            model.__table__.create(db.engine)
        for i in (1, 2, 3):
            db.session.add(User(id=i, name=str(i), email=f"{i}@example.org", sub=str(i)))
        db.session.add(Course(id=1, title="Course", instructor_id=1))
        db.session.add(Module(id=1, title="Module", course_id=1))
        db.session.add(Lesson(id=1, module_id=1, title="Lesson"))
        db.session.commit()

    def signed_in(i):
        client = app.test_client()
        with client.session_transaction() as s:
            s["user"] = {"sub": str(i), "mode": "teacher"}
        return client
    return signed_in


def test_visibility_and_editing(viewer):
    teacher, student, other = map(viewer, (1, 2, 3))
    note = dict(body="**hi** <script>alert(1)</script>", start=200, end=600, shared=True)
    shared = teacher.post(URL, json=note).json["notes"][0]
    assert "<strong>hi</strong>" in shared["html"] and "script" not in shared["html"]
    assert student.post(URL, json=note).status_code == 403
    assert student.delete(URL, json={"id": shared["id"]}).status_code == 403
    note.update(shared=False, body="private")
    both = student.post(URL, json=note).json["notes"]
    assert len(both) == 2 and both[0]["body"] is None
    for client in (teacher, other):
        assert len(client.get(URL).json["notes"]) == 1
        assert client.delete(URL, json={"id": both[1]["id"]}).status_code == 404
    assert student.get(URL[:-1] + "b").json["notes"] == []
    assert student.delete(URL, json={"id": both[1]["id"]}).status_code == 200


def test_ranges(viewer):
    client = viewer(2)
    def save(a, b, **extra):
        return client.post(URL, json=dict(body="test", start=a, end=b, **extra))

    assert save(0, 0).status_code == save(-1, 4).status_code == 400
    first = save(0, 100).json["notes"][0]["id"]
    assert save(100, 200).status_code == 200
    assert save(99, 101).status_code == 409
    assert save(0, 101, id=first).status_code == 409
    assert save(1, 100, id=first).status_code == 200


def test_lesson_overrides_course(viewer):
    teacher, student = viewer(1), viewer(2)
    assert teacher.get(URL).json["instructor"]
    with teacher.application.app_context():
        db.session.get(Lesson, 1).instructor_id = 2
        db.session.commit()
    assert not teacher.get(URL).json["instructor"]
    assert student.get(URL).json["instructor"]
