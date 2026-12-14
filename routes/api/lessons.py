""""""
from flask import jsonify, request, session

from lib.edu.lesson_management import lesson_fields, progress_fields
from routes.assistant import create_job


def lesson_route(db, lesson_id):
    from models.lessons import Lesson, Module
    lesson = Lesson.query.get(lesson_id)
    if not lesson:
        return jsonify({"error": "Lesson not found."}), 404
    if request.method == 'GET':
        return jsonify(lesson.json())
    elif request.method == 'PUT':
        try:
            fields = lesson_fields(request.json, creating=False)
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        if db.session.get(Module, fields["module_id"]) is None:
            return jsonify(error="Module not found."), 400
        for name, value in fields.items():
            setattr(lesson, name, value)
        db.session.commit()
        return jsonify({"message": "Lesson updated successfully."})
    elif request.method == 'DELETE':
        db.session.delete(lesson)
        db.session.commit()
        return jsonify({"message": "Lesson deleted successfully."})
    else:
        return jsonify({"error": "Invalid request method."}), 400


def lessons_route(db):
    from models.lessons import Lesson, Module
    if request.method == 'GET':
        lessons = Lesson.query.all()
        print("DEBUG PRINT /api/lessons:", lessons)
        return jsonify([lesson.json() for lesson in lessons])
    elif request.method == 'POST':
        try:
            fields = lesson_fields(request.json, creating=True)
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        if db.session.get(Module, fields["module_id"]) is None:
            return jsonify(error="Module not found."), 400
        lesson = Lesson(**fields)
        db.session.add(lesson)
        db.session.commit()
        return jsonify({"message": "Lesson added successfully."})
    else:
        return jsonify({"error": "Invalid request method."}), 400


def mark_lesson_complete_route():
    return _save_progress(completing=True)


def update_lesson_progress_route():
    return _save_progress(completing=False)


def _save_progress(*, completing):
    from models.user import User

    if 'user' not in session:
        return jsonify(error="User not authenticated"), 401
    try:
        lesson_id, percentage, minutes = progress_fields(request.get_json(), completing=completing)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400

    try:
        user = User.find_by_sub(session['user']['sub'])
        if not user:
            return jsonify(error="User not found"), 404
        if completing:
            progress = user.mark_lesson_complete(lesson_id, percentage)
            return jsonify(
                success=True, message="Lesson marked as complete",
                new_percentage=progress.percentage_completed, is_completed=progress.is_completed,
                completion_date=progress.completion_date.isoformat() if progress.completion_date else None,
                overall_stats=user.get_completion_stats(),
            )
        progress = user.update_lesson_progress(lesson_id, percentage, minutes)
        return jsonify(
            success=True, message="Progress updated successfully",
            percentage_completed=progress.percentage_completed, is_completed=progress.is_completed,
            time_spent_minutes=progress.time_spent_minutes,
            last_accessed=progress.last_accessed.isoformat() if progress.last_accessed else None,
        )
    except Exception as exc:
        action = "mark lesson complete" if completing else "update progress"
        return jsonify(error=f"Failed to {action}: {exc}"), 500


def get_lesson_progress_route(lesson_id):
    if 'user' not in session:
        return jsonify({"error": "User not authenticated"}), 401

    try:
        # Get user from database
        from models.user import User
        user_sub = session['user']['sub']
        user = User.find_by_sub(user_sub)

        if not user:
            return jsonify({"error": "User not found"}), 404

        # Get progress for this lesson
        progress = user.get_lesson_progress(lesson_id)

        if progress:
            return jsonify({
                "success": True,
                "progress": progress.json()
            })
        else:
            return jsonify({
                "success": True,
                "progress": {
                    "percentage_completed": 0,
                    "is_completed": False,
                    "time_spent_minutes": 0
                }
            })

    except Exception as e:
        return jsonify({"error": f"Failed to get progress: {str(e)}"}), 500

def submit_question_route(r):
    """Lesson tutor: save the question to the lesson's chat and queue it for /stream."""
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"error": "No data provided"}), 400

    lesson_id = data.get('lesson_id')
    question = (data.get('question') or '').strip()
    if not lesson_id or not question:
        return jsonify({"error": "Lesson ID and question are required"}), 400

    from models.lessons import Lesson
    from models.user import User
    from utils.api_key_manager import get_user_api_key
    lesson = Lesson.query.get(lesson_id)
    if not lesson:
        return jsonify({"error": "Lesson not found"}), 404
    if not get_user_api_key(session['user']['sub']):
        return jsonify({"error": "No OpenAI API key configured. Please set your API key in Settings."}), 400

    user = User.find_by_sub(session['user']['sub'])
    if user is None:
        return jsonify({"error": "User not found"}), 404
    user.add_chat_message(lesson.id, 'user', question)

    return create_job(r, question, lesson_id=lesson.id)

def chat_history_route(lesson_id):
    if 'user' not in session:
        return jsonify({"error": "User not authenticated"}), 401
    from models.user import User
    user_sub = session['user']['sub']
    user = User.find_by_sub(user_sub)
    if not user:
        return jsonify({"error": "User not found"}), 404

    if request.method == 'GET':
        chat = user.get_chat_history(lesson_id)
        if not chat:
            return jsonify({"messages": []})
        # Convert messages to the format expected by frontend
        messages = []
        for message in chat.messages:
            messages.append({
                'type': message.message_type,
                'content': message.content,
                'timestamp': message.created_at.isoformat() if message.created_at else None
            })
        return jsonify({"messages": messages})

    elif request.method == 'POST':
        data = request.get_json()
        if not data or 'type' not in data or 'content' not in data:
            return jsonify({"error": "Missing type or content in request body"}), 400
        message_type = data['type']  # 'user' or 'assistant'
        content = data['content']
        chat = user.add_chat_message(lesson_id, message_type, content)
        # Return updated messages in the format expected by frontend
        messages = []
        for message in chat.messages:
            messages.append({
                'type': message.message_type,
                'content': message.content,
                'timestamp': message.created_at.isoformat() if message.created_at else None
            })
        return jsonify({"success": True, "messages": messages})

    elif request.method == 'DELETE':
        chat = user.clear_chat_history(lesson_id)
        return jsonify({"success": True, "messages": []})

    else:
        return jsonify({"error": "Invalid request method."}), 400
