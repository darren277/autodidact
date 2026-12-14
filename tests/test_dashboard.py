from database import db
from models.lessons import Course, Lesson, Module
from models.user import User


def test_dashboard(app, client, clean_db):
    client.get("/login/dev")
    with app.app_context():
        course = Course(title="Test course")
        db.session.add(course)
        db.session.flush()
        module = Module(title="Basics", course_id=course.id)
        db.session.add(module)
        db.session.flush()
        first, second = [Lesson(title=name, module_id=module.id, published=True)
                         for name in ("Introduction", "Variables")]
        db.session.add_all([first, second])
        db.session.commit()
        user = User.query.one()
        user.mark_lesson_complete(first.id)
        user.update_lesson_progress(second.id, 60, time_spent_minutes=20)
        assert user.get_next_recommended_lesson() == second
        assert user.get_completion_stats()["completed_lessons"] == 1
    response = client.get("/dashboard")
    assert response.status_code == 200
    assert "Variables" in response.get_data(as_text=True)
