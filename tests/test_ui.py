"""Run with uv run pytest -m ui after installing Chromium."""
import threading
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from database import db
from models.lessons import Course, Module, Lesson


@pytest.fixture
def live_lesson(app, clean_db, monkeypatch):
    monkeypatch.setitem(app.config, "WTF_CSRF_ENABLED", True)
    with app.app_context():
        course = Course(title="Browser course", published=True)
        db.session.add(course)
        db.session.flush()
        module = Module(title="Basics", course_id=course.id)
        db.session.add(module)
        db.session.flush()
        lesson = Lesson(title="Browser lesson", module_id=module.id, published=True,
                        content="[Video: Demo](https://example.org/demo.mp4)")
        db.session.add(lesson)
        db.session.commit()
        lesson_id = lesson.id
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", lesson_id
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


@pytest.mark.ui
def test_personal_video_note_round_trip(live_lesson):
    origin, lesson_id = live_lesson
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        # Keep third-party CDNs and media out of this paused-player test.
        page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin + "/")
                   else route.abort())
        try:
            page.goto(origin + "/login/dev")
            page.goto(f"{origin}/view_lesson/{lesson_id}")
            box = page.locator(".video-notes")
            expect(page.locator("video[title='Demo']")).to_be_visible()
            box.get_by_role("textbox").fill("Remember **this**")
            expect(box.get_by_label("Start (s)")).to_have_value("0")
            box.get_by_role("button", name="Save note").click()
            expect(box.get_by_role("status")).to_have_text("Note saved.")
            page.reload()
            expect(box.locator(".vn-private p strong")).to_have_text("this")
            box.locator("summary").click()
            expect(box.locator(".vn-list")).to_contain_text("0:00 – 0:05")
            page.once("dialog", lambda dialog: dialog.accept())
            box.get_by_role("button", name="Delete").click()
            expect(box.locator("summary")).to_have_text("All notes (0)")
        except Exception:
            Path("test-results").mkdir(exist_ok=True)
            page.screenshot(path="test-results/video-notes.png", full_page=True)
            raise
        finally:
            browser.close()
