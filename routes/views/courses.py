from flask import redirect, url_for, flash


def delete_course_route(db, course_id):
    from models.lessons import Course

    course = Course.query.get(course_id)
    if not course:
        flash('Course not found', 'error')
        return redirect(url_for('list_courses'))

    try:
        db.session.delete(course)
        db.session.commit()
        flash('Course deleted successfully!', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Error deleting course: {str(e)}', 'error')

    return redirect(url_for('list_courses'))
