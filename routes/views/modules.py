""""""
from flask import render_template, request, redirect, url_for, flash, session, jsonify

def _other_modules(module):
    """Every module except this one, for the prerequisite / related pickers."""
    from models.lessons import Module
    q = Module.query.order_by(Module.course_id, Module.order, Module.id)
    return [m for m in q.all() if m.id != module.id]


def _set_prerequisites_from_form(module):
    """Replace the module's prerequisites with the ids picked in the form (refusing cycles)."""
    from lib.edu.graph import set_prerequisites
    from models.lessons import Module
    ids = [int(p) for p in request.form.getlist('prerequisites[]') if p.isdigit()]
    picked = Module.query.filter(Module.id.in_(ids)).all() if ids else []
    set_prerequisites(module, [m for m in picked if m is not module])


def create_module_route(db):
    from models.lessons import Module, Course

    courses = Course.query.all()
    if request.method == 'GET':
        # Create an empty module object for the form
        empty_module = Module()
        return render_template('modules/edit.html', module=empty_module, courses=courses,
                               other_modules=_other_modules(empty_module))

    elif request.method == 'POST':
        # Create new module with form data
        module = Module()
        module.title = request.form.get('title', '')
        module.description = request.form.get('description', '')
        module.overview = request.form.get('overview', '')
        module.resources = request.form.get('resources', '')
        module.assessment = request.form.get('assessment', '')
        module.course_id = request.form.get('course_id')
        import json
        learning_outcomes = request.form.getlist('learning_outcomes[]')
        module.learning_outcomes = json.dumps([outcome.strip() for outcome in learning_outcomes if outcome.strip()])
        related_modules = request.form.getlist('related_modules[]')
        module.related_modules = json.dumps([int(r) for r in related_modules if r.isdigit()])
        try:
            _set_prerequisites_from_form(module)
        except ValueError as e:
            flash(f'Prerequisites not saved: {e}', 'error')
        try:
            db.session.add(module)
            db.session.commit()
            flash('Module created successfully!', 'success')
            return redirect(url_for('list_modules'))
        except Exception as e:
            db.session.rollback()
            flash(f'Error creating module: {str(e)}', 'error')
            return render_template('modules/edit.html', module=module, courses=courses,
                                   other_modules=_other_modules(module))


def edit_module_route(db, module_id):
    from models.lessons import Module, Course

    courses = Course.query.all()
    if request.method == 'GET':
        module = Module.query.get(module_id)
        if not module:
            flash('Module not found', 'error')
            return redirect(url_for('list_modules'))
        return render_template('modules/edit.html', module=module, courses=courses,
                                   other_modules=_other_modules(module))

    elif request.method == 'POST':
        module = Module.query.get(module_id)
        if not module:
            flash('Module not found', 'error')
            return redirect(url_for('list_modules'))
        module.title = request.form.get('title', '')
        module.description = request.form.get('description', '')
        module.overview = request.form.get('overview', '')
        module.resources = request.form.get('resources', '')
        module.assessment = request.form.get('assessment', '')
        module.course_id = request.form.get('course_id')
        import json
        learning_outcomes = request.form.getlist('learning_outcomes[]')
        module.learning_outcomes = json.dumps([outcome.strip() for outcome in learning_outcomes if outcome.strip()])
        related_modules = request.form.getlist('related_modules[]')
        module.related_modules = json.dumps([int(r) for r in related_modules if r.isdigit()])
        try:
            _set_prerequisites_from_form(module)
        except ValueError as e:
            flash(f'Prerequisites not saved: {e}', 'error')
        try:
            db.session.commit()
            flash('Module updated successfully!', 'success')
            return redirect(url_for('list_modules'))
        except Exception as e:
            db.session.rollback()
            flash(f'Error updating module: {str(e)}', 'error')
            return render_template('modules/edit.html', module=module, courses=courses,
                                   other_modules=_other_modules(module))

def view_module_route(module_id):
    from models.lessons import Module, Lesson
    module = Module.query.get(module_id)
    if not module:
        return jsonify({"error": "Module not found"}), 404

    # Get lessons for this module
    lessons = Lesson.query.filter_by(module_id=module_id).all()

    # Get user progress if authenticated
    user = None
    if 'user' in session:
        from models.user import User
        user_sub = session['user']['sub']
        user = User.find_by_sub(user_sub)

    # Build lesson cards with actual progress
    lesson_cards = []
    completed_count = 0
    for i, lesson in enumerate(lessons, 1):
        status = ""
        icon = ""
        action = "Start"

        if user:
            # Get actual progress for this lesson
            progress = user.get_lesson_progress(lesson.id)
            if progress:
                if progress.is_completed:
                    status = "completed"
                    icon = "✓"
                    action = "Review"
                    completed_count += 1
                elif progress.percentage_completed > 0:
                    status = "current"
                    icon = "•"
                    action = "Continue"
                else:
                    status = ""
                    icon = ""
                    action = "Start"
            else:
                # No progress record exists
                status = ""
                icon = ""
                action = "Start"
        else:
            # No user logged in, show default state
            status = ""
            icon = ""
            action = "Start"

        lesson_cards.append({
            "id": lesson.id,
            "status": status,
            "icon": icon,
            "title": f"{i}. {lesson.title}",
            "description": lesson.content[:100] + "..." if len(lesson.content) > 100 else lesson.content,
            "duration": f"{lesson.estimated_time_hours}h {lesson.estimated_time_minutes}m" if lesson.estimated_time_hours > 0 else f"{lesson.estimated_time_minutes}m",
            "action": action,
            "progress_percentage": progress.percentage_completed if user and progress else 0
        })

    # Build module data structure
    module_data = {
        "title": module.title,
        "page_title": module.title,
        "module_progress": {
            "completed": completed_count,
            "total": len(lessons),
            "percentage": int((completed_count / len(lessons)) * 100) if lessons else 0
        },
        "module_download_materials_link": "#",  # TODO: Implement download functionality
        "module_take_quiz_link": url_for('module_complete', module_id=module.id),
        "module_description": f"<p>This module contains {len(lessons)} lessons covering various topics.</p>",
        "lesson_cards": lesson_cards,
        "resources": []  # TODO: Add resources field to model
    }

    # Fetch related modules (prerequisites are module.prerequisites)
    related_modules = {}

    if module.get_related_modules():
        related_ids = module.get_related_modules()
        related_modules_list = Module.query.filter(Module.id.in_(related_ids)).all()
        related_modules = {m.id: m for m in related_modules_list}

    return render_template(
        'modules/view.html',
        active_page=f'module_{module_id}',
        module=module,  # Pass the module object for teacher view
        related_modules=related_modules,
        **module_data,
        user=session['user']
    )


def module_complete_route(module_id):
    """End of a module: lesson progress and the module's quizzes."""
    from models.lessons import Lesson, Module, UserProgress
    from models.user import User
    from routes.quiz import card_counts, deck_history, decks_for

    module = Module.query.get(module_id)
    if not module:
        return jsonify({"error": "Module not found"}), 404
    user = User.find_by_sub(session['user']['sub'])

    lessons = Lesson.query.filter_by(module_id=module.id).order_by(Lesson.order, Lesson.id).all()
    done_ids = {p.lesson_id for p in UserProgress.query.filter(
        UserProgress.user_id == user.id, UserProgress.lesson_id.in_([l.id for l in lessons] or [-1]),
        UserProgress.is_completed.is_(True))}

    decks = decks_for(user, lesson_ids=[l.id for l in lessons], module_ids=[module.id])
    ids = [d.id for d in decks]
    return render_template('modules/complete.html', module=module, lessons=lessons, done_ids=done_ids,
                           decks=decks, counts=card_counts(ids), history=deck_history(user, ids))
