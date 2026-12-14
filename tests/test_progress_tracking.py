from database import db
from models.lessons import Lesson
from models.user import User


def test_progress_tracking(app, client, clean_db):
    client.get("/login/dev")
    with app.app_context():
        user = User.query.one()
        a, b = Lesson(title="First"), Lesson(title="Second")
        db.session.add_all([a, b])
        db.session.commit()
        assert user.get_or_create_lesson_progress(a.id).percentage_completed == 0
        user.update_lesson_progress(a.id, 50, time_spent_minutes=15)
        user.mark_lesson_complete(b.id)
        assert user.get_lesson_progress(a.id).time_spent_minutes == 15
        assert user.get_lesson_progress(a.id).percentage_completed == 50
        assert len(user.get_all_progress()) == 2
        assert [p.lesson_id for p in user.get_completed_lessons()] == [b.id]
        assert user.get_completion_stats()["completion_percentage"] == 50
