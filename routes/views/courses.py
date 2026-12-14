""""""
from flask import render_template, request, flash, redirect, url_for

def _other_courses(course):
    from models.lessons import Course
    return [c for c in Course.query.order_by(Course.code, Course.title).all() if c.id != course.id]


def _number(name, cast):
    raw = (request.form.get(name) or '').strip()
    if not raw:
        return None
    try:
        value = cast(raw)
    except ValueError:
        raise ValueError(f'{name.replace("_", " ")} must be a number')
    if value < 0:
        raise ValueError(f'{name.replace("_", " ")} must not be negative')
    return value


def _apply_syllabus_form(course):
    """Entry requirements, syllabus fields and prerequisite courses from the course form."""
    import json
    from lib.edu.graph import set_prerequisites
    from models.lessons import Course
    requirements = request.form.getlist('requirements[]')
    course.requirements = json.dumps([r.strip() for r in requirements if r.strip()])
    course.code = (request.form.get('code') or '').strip()[:50] or None
    course.term = (request.form.get('term') or '').strip()[:50] or None
    course.subject_code = (request.form.get('subject_code') or '').strip()[:50] or None
    course.rationale = (request.form.get('rationale') or '').strip() or None
    try:
        course.credits = _number('credits', float)
        course.estimated_hours = _number('estimated_hours', int)
    except ValueError as e:
        flash(str(e), 'error')
    ids = [int(i) for i in request.form.getlist('prerequisite_courses[]') if i.isdigit()]
    picked = Course.query.filter(Course.id.in_(ids)).all() if ids else []
    try:
        set_prerequisites(course, [c for c in picked if c is not course])
    except ValueError as e:
        flash(f'Prerequisites not saved: {e}', 'error')


def create_course_route(db):
    from models.lessons import Course

    if request.method == 'GET':
        # Create an empty course object for the form
        empty_course = Course()
        return render_template('courses/edit.html', course=empty_course, other_courses=_other_courses(empty_course))

    elif request.method == 'POST':
        # Create new course with form data
        course = Course()
        course.title = request.form.get('title', '')
        course.description = request.form.get('description', '')
        course.overview = request.form.get('overview', '')

        # Handle objectives
        import json
        objectives = request.form.getlist('objectives[]')
        course.objectives = json.dumps([obj.strip() for obj in objectives if obj.strip()])

        _apply_syllabus_form(course)

        try:
            db.session.add(course)
            db.session.commit()
            flash('Course created successfully!', 'success')
            return redirect(url_for('list_courses'))
        except Exception as e:
            db.session.rollback()
            flash(f'Error creating course: {str(e)}', 'error')
            return render_template('courses/edit.html', course=course, other_courses=_other_courses(course))


def edit_course_route(db, course_id):
    from models.lessons import Course
    from flask import request, flash, redirect, url_for

    if request.method == 'GET':
        course = Course.query.get(course_id)
        if not course:
            flash('Course not found', 'error')
            return redirect(url_for('list_courses'))
        return render_template('courses/edit.html', course=course, other_courses=_other_courses(course))

    elif request.method == 'POST':
        course = Course.query.get(course_id)
        if not course:
            flash('Course not found', 'error')
            return redirect(url_for('list_courses'))

        # Update course with form data
        course.title = request.form.get('title', '')
        course.description = request.form.get('description', '')
        course.overview = request.form.get('overview', '')

        # Handle objectives
        import json
        objectives = request.form.getlist('objectives[]')
        course.objectives = json.dumps([obj.strip() for obj in objectives if obj.strip()])

        _apply_syllabus_form(course)

        try:
            db.session.commit()
            flash('Course updated successfully!', 'success')
            return redirect(url_for('list_courses'))
        except Exception as e:
            db.session.rollback()
            flash(f'Error updating course: {str(e)}', 'error')
            return render_template('courses/edit.html', course=course, other_courses=_other_courses(course))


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
