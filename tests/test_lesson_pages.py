"""Lesson view, teacher preview, and the practice page."""
import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from database import db
from models.lessons import Course, Lesson, Module, Notes, UserProgress
from models.user import User


@pytest.fixture
def data(app, client, clean_db):
    """Dev user plus one module with three lessons (Markdown content/examples/exercises)."""
    client.get("/login/dev")
    with app.app_context():
        user = User.query.one()
        course = Course(title="Programming"); db.session.add(course); db.session.flush()
        module = Module(title="Python Basics", course_id=course.id); db.session.add(module); db.session.flush()
        l1 = Lesson(title="Variables", module_id=module.id, order=1, published=True,
                    content="Variables **name** values. <script>alert('x')</script>",
                    examples="```python\nx = 1\n```", exercises="1. Create a variable `age`.")
        l2 = Lesson(title="Control Flow", module_id=module.id, order=2, published=False,
                    content="If statements.", exercises="Write an `if`/`else`.")
        l3 = Lesson(title="Functions", module_id=module.id, order=3, content="def ...", exercises="")
        db.session.add_all([l1, l2, l3]); db.session.flush()
        l1.related_lessons = json.dumps([l3.id])
        db.session.commit()
        return SimpleNamespace(user_id=user.id, l1=l1.id, l2=l2.id, l3=l3.id, module=module.id)


# --- view ---------------------------------------------------------------------------

def test_view_renders_markdown_content_safely(client, data):
    html = client.get(f"/view_lesson/{data.l1}").get_data(as_text=True)
    assert "Variables <strong>name</strong> values." in html          # content was blank before
    assert '<code class="language-python">x = 1' in html              # examples rendered
    assert "Create a variable <code>age</code>" in html                # exercises rendered
    assert "alert('x')" not in html                                    # script stripped
    assert "<title>Variables | Python Basics |" in html                # module title was missing


def test_view_links_neighbours_and_related(client, data):
    html = client.get(f"/view_lesson/{data.l2}").get_data(as_text=True)
    assert f'href="/view_lesson/{data.l1}" class="nav-button prev"' in html
    assert f'href="/view_lesson/{data.l3}" class="nav-button next"' in html

    html = client.get(f"/view_lesson/{data.l1}").get_data(as_text=True)
    assert f'<a href="/view_lesson/{data.l3}">' in html and "Functions" in html  # related lesson

    html = client.get(f"/view_lesson/{data.l3}").get_data(as_text=True)
    assert f"/module_complete/{data.module}" in html  # last lesson


def test_missing_audio_file_hides_player(client, data):
    html = client.get(f"/view_lesson/{data.l1}").get_data(as_text=True)
    assert "/audio_notes/presentation" not in html


# --- preview ------------------------------------------------------------------------

def test_preview_is_the_student_view_read_only(app, client, data):
    with app.app_context():
        db.session.add(Notes(lesson_id=data.l2, user_id=data.user_id, content="my private notes"))
        db.session.commit()
    client.post("/toggle_mode", json={"mode": "teacher"})
    assert "Edit Lesson" in client.get(f"/view_lesson/{data.l2}").get_data(as_text=True)  # really a teacher

    html = client.get(f"/preview_lesson/{data.l2}").get_data(as_text=True)
    assert 'class="preview-banner"' in html
    assert "Draft: not visible to students yet" in html
    assert "If statements." in html
    assert "Mark as Complete" in html and 'data-action="mark-complete"\n                            disabled' in html
    assert "my private notes" not in html          # the teacher's own notes aren't shown
    assert 'id="clear-chat"' not in html and "preview: true" in html
    assert "Edit Lesson" not in html               # teacher toolbar hidden: it's the student view

    # The normal view is unaffected.
    html = client.get(f"/view_lesson/{data.l2}").get_data(as_text=True)
    assert "preview-banner" not in html and "preview: false" in html


def test_preview_published_badge_and_404(client, data):
    assert "Published" in client.get(f"/preview_lesson/{data.l1}").get_data(as_text=True)
    assert client.get("/preview_lesson/99999").status_code == 404


# --- practice -----------------------------------------------------------------------

def test_practice_lists_studied_lessons_first(app, client, data):
    with app.app_context():
        now = datetime.utcnow()
        db.session.add_all([
            UserProgress(user_id=data.user_id, lesson_id=data.l1, is_completed=True,
                         percentage_completed=100, last_accessed=now - timedelta(days=2)),
            UserProgress(user_id=data.user_id, lesson_id=data.l2, percentage_completed=40,
                         last_accessed=now),
        ])
        db.session.commit()
    html = client.get("/practice").get_data(as_text=True)
    studied = html.index("From lessons you")
    assert studied < html.index("Control Flow") < html.index("Variables")  # most recent first
    assert "40% through" in html and "Completed" in html
    assert "Functions" not in html                                          # no exercises
    assert "Create a variable <code>age</code>" in html


def test_practice_without_progress(client, data):
    html = client.get("/practice").get_data(as_text=True)
    assert "From lessons you" not in html and "<h2>Exercises</h2>" in html
    assert html.count('class="practice-card"') == 2


def test_practice_empty(app, client, clean_db):
    client.get("/login/dev")
    html = client.get("/practice").get_data(as_text=True)
    assert "No lessons have exercises yet." in html
