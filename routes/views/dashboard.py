from datetime import datetime

from flask import current_app, session, redirect, url_for, render_template, request, jsonify

from lib.edu.dashboard import dashboard_data


def dashboard_route():
    from lib.quiz.schedule import due_count
    from models.user import User
    from routes.quiz import decks_completed

    if 'user' not in session:
        return redirect(url_for('login'))

    account = session['user']
    now = datetime.utcnow()
    data = dashboard_data([], None, now=now)
    try:
        user = User.find_by_sub(account['sub'])
        if user:
            data = dashboard_data(user.progress_records, user.get_next_recommended_lesson(), now=now,
                                  quizzes_passed=decks_completed(user), cards_due=due_count(user))
    except Exception:
        current_app.logger.exception("Error loading dashboard data")
    return render_template('dashboard.html', active_page='dashboard', user=account, **data)


def toggle_mode_route():
    print(f"DEBUG: toggle_mode called")
    print(f"DEBUG: Session: {session}")
    print(f"DEBUG: Request headers: {dict(request.headers)}")
    print(f"DEBUG: Request data: {request.get_data()}")

    if 'user' not in session:
        print("DEBUG: No user in session")
        return jsonify({"error": "User not authenticated"}), 401

    try:
        data = request.get_json()
        print(f"DEBUG: Parsed JSON data: {data}")

        if data and 'mode' in data:
            new_mode = data['mode']
            print(f"DEBUG: Switching to mode: {new_mode}")
            print(f"DEBUG: Session before change: {session}")
            if new_mode in ['student', 'teacher']:
                session['user']['mode'] = new_mode
                session.modified = True  # Mark session as modified
                print(f"DEBUG: Session after change: {session}")
                print(f"DEBUG: Session modified flag: {session.modified}")
                print(f"DEBUG: Mode updated in session: {session['user']['mode']}")
                return jsonify({"message": "Mode toggled successfully", "mode": new_mode})
            else:
                print(f"DEBUG: Invalid mode: {new_mode}")
                return jsonify({"error": "Invalid mode"}), 400
        else:
            # Fallback to toggle behavior if no mode specified
            current_mode = session['user']['mode']
            print(f"DEBUG: No mode specified, toggling from: {current_mode}")
            if current_mode == 'student':
                session['user']['mode'] = 'teacher'
            else:
                session['user']['mode'] = 'student'
            session.modified = True  # Mark session as modified
            print(f"DEBUG: Mode toggled to: {session['user']['mode']}")
            return jsonify({"message": "Mode toggled successfully", "mode": session['user']['mode']})
    except Exception as e:
        print(f"DEBUG: Exception in toggle_mode: {e}")
        return jsonify({"error": str(e)}), 500
