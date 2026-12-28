from io import BytesIO

import pytest

from database import db
from models.lessons import AuthoringFile, Course, Lesson, Module


@pytest.fixture
def teacher(app, client, clean_db):
    client.get("/login/dev")
    client.post("/toggle_mode", json={"mode": "teacher"})
    with app.app_context():
        course = Course(title="Biology")
        module = Module(title="Plants", course=course)
        db.session.add(Lesson(title="Roots", content="First", module=module))
        db.session.commit()
    return client


def test_lesson_metadata_relationships_and_files(app, teacher):
    form = dict(title="Leaves", module_id=1, content="Veins", overview="Structure",
                examples="Oak", exercises="Sketch", estimated_hours="1", estimated_minutes="0",
                difficulty="advanced", tags="tree, leaf", lesson_order="2", action="publish")
    form.update({"prerequisites[]": "1", "related_lessons[]": "1"})
    response = teacher.post("/create_lesson", data={
        **form, "attachment_files[]": (BytesIO(b"handout"), "notes.pdf"),
        "featured_image": (BytesIO(b"GIF89a123"), "photo.gif")})
    assert response.status_code == 302
    with app.app_context():
        item = Lesson.query.filter_by(title="Leaves").one()
        assert item.published and item.order == 2 and item.difficulty == "advanced"
        assert (item.estimated_time_hours, item.estimated_time_minutes) == (1, 0)
        assert item.get_tags() == ["tree", "leaf"]
        assert [p.id for p in item.prerequisites] == item.get_related_lessons() == [1]
        assert (item.overview, item.examples, item.exercises) == ("Structure", "Oak", "Sketch")
        attachment, = item.get_attachments()
        image = item.featured_image
        url = f"/edit_lesson/{item.id}"
    assert teacher.get(image).mimetype == "image/gif"
    assert teacher.get(attachment["url"]).data == b"handout"
    assert b"notes.pdf" in teacher.get(url).data
    form.update(action="save", remove_featured_image="1", title="Leaf anatomy")
    form["remove_attachments[]"] = attachment["id"]
    assert teacher.post(url, data=form).status_code == 302
    with app.app_context():
        assert Lesson.query.filter_by(title="Leaf anatomy").one().published
        assert AuthoringFile.query.count() == 0


def test_invalid_fields_and_upload_rollback(app, teacher):
    data = dict(title="Changed", module_id=1, content="Revised", tags="keep this", action="publish")
    for invalid in ({"estimated_minutes": "60"}, {"module_id": "999"}, {"prerequisites[]": "1"},
                    {"attachment_files[]": (BytesIO(b"wrong"), "notes.exe")}):
        response = teacher.post("/edit_lesson/1", data={**data, **invalid})
        assert response.status_code == 400
        assert b"Revised" in response.data and b"keep this" in response.data
        with app.app_context():
            lesson = db.session.get(Lesson, 1)
            assert lesson.title == "Roots" and lesson.content == "First" and not lesson.published
    assert teacher.post("/edit_course/1", data={"title": "New", "credits": "-2"}).status_code == 400
    with app.app_context():
        assert db.session.get(Course, 1).title == "Biology"


def test_module_save_detach_add_and_delete(app, teacher):
    data = dict(title="Plant life", course_id=1, difficulty="advanced", tags=" a, b ",
                module_order=4, resources="Notes", assessment="Exam", action="publish")
    assert teacher.post("/delete_module/1").status_code == 302
    assert teacher.post("/edit_module/1", data={**data, "remove_lessons[]": "1"}).status_code == 302
    with app.app_context():
        item = db.session.get(Module, 1)
        assert item.order == 4 and item.published and item.tags == ["a", "b"]
        assert item.difficulty == "advanced" and item.resources == "Notes" and item.assessment == "Exam"
        assert db.session.get(Lesson, 1).module_id is None
    assert teacher.post("/create_module", data={**data, "add_lessons[]": "1"}).status_code == 302
    teacher.post("/delete_module/1")
    with app.app_context():
        assert db.session.get(Module, 1) is None
        assert db.session.get(Lesson, 1).module_id == 2


def test_lesson_authoring_requires_teacher_mode(teacher):
    teacher.post("/toggle_mode", json={"mode": "student"})
    assert teacher.get("/create_lesson").status_code == 403
    assert teacher.post("/edit_lesson/1", data={}).status_code == 403


def test_saved_course_and_module_markdown(app, teacher):
    assert teacher.post("/edit_course/1", data={
        "title": "Plants", "overview": "**Overview**", "action": "publish",
    }).status_code == 302
    assert b"<strong>Overview</strong>" in teacher.get("/view_course/1").data
    assert teacher.post("/edit_module/1", data={
        "title": "Habitats", "course_id": 1, "resources": "**Atlas**",
        "attachment_files[]": (BytesIO(b"notes"), "notes.pdf"),
    }).status_code == 302
    for mode in ("teacher", "student"):
        teacher.post("/toggle_mode", json={"mode": mode})
        html = teacher.get("/module/1").data
        assert b"<strong>Atlas</strong>" in html and b"notes.pdf" in html
    with app.app_context():
        assert db.session.get(Course, 1).published
