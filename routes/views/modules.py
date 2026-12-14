from flask import render_template, session, jsonify, url_for


def view_module_route(module_id):
    from models.lessons import Module, Lesson
    module = Module.query.get(module_id)
    if not module:
        return jsonify({"error": "Module not found"}), 404

    # Get lessons for this module
    lessons = Lesson.query.filter_by(module_id=module_id).order_by(Lesson.order, Lesson.id).all()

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
            "order": lesson.order,
            "status": status,
            "icon": icon,
            "title": f"{i}. {lesson.title}",
            "description": lesson.overview or (lesson.content or "")[:100],
            "duration": f"{lesson.estimated_time_hours}h {lesson.estimated_time_minutes}m" if lesson.estimated_time_hours else f"{lesson.estimated_time_minutes}m",
            "action": action,
            "progress_percentage": progress.percentage_completed if user and progress else 0
        })

    from utils.render import markdown_to_html
    module_data = {
        "title": module.title,
        "page_title": module.title,
        "module_progress": {
            "completed": completed_count,
            "total": len(lessons),
            "percentage": int((completed_count / len(lessons)) * 100) if lessons else 0
        },
        "module_take_quiz_link": url_for('module_complete', module_id=module.id),
        "module_content": {name: markdown_to_html(getattr(module, name))
                           for name in ("overview", "resources", "assessment")},
        "lesson_cards": lesson_cards,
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
