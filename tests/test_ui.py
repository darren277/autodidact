"""Run with uv run pytest -m ui after installing Chromium."""
import re
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from database import db
from lib.quiz.decks import import_deck_data
from models.lessons import Course, Module, Lesson
from models.quiz import CardReview

pytestmark = pytest.mark.ui
CAPITALS = {"Ohio": "Columbus", "Texas": "Austin", "Utah": "Salt Lake City"}


@pytest.fixture
def site(app, clean_db, monkeypatch):
    monkeypatch.setitem(app.config, "WTF_CSRF_ENABLED", True)
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


@contextmanager
def signed_in(site, request):
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(base_url=site)
        page.set_default_timeout(8000)
        page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(site + "/")
                   else route.abort())
        try:
            page.goto("/login/dev")
            yield page
        except Exception:
            Path("test-results").mkdir(exist_ok=True)
            page.screenshot(path=f"test-results/{request.node.name}.png", full_page=True)
            raise
        finally:
            browser.close()


@pytest.fixture
def lesson(app, site):
    with app.app_context():
        course = Course(title="Browser course", published=True)
        db.session.add(course)
        db.session.flush()
        module = Module(title="Basics", course_id=course.id)
        db.session.add(module)
        db.session.flush()
        item = Lesson(title="Browser lesson", module_id=module.id, published=True,
                      content="[Video: Demo](https://example.org/demo.mp4)")
        db.session.add(item)
        db.session.commit()
        return item.id


def test_personal_video_note_round_trip(site, lesson, request):
    with signed_in(site, request) as page:
        page.goto(f"/view_lesson/{lesson}")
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


def test_author_publish_and_read_curriculum(app, site, lesson, request):
    with app.app_context():
        db.session.add(Course(title="Extension", published=True))
        db.session.commit()

    with signed_in(site, request) as page:
        page.goto("/curricula")
        page.locator(".mode-toggle-label").click()
        page.get_by_role("link", name="New curriculum").click()
        page.get_by_label("Title", exact=True).fill("Draft pathway")
        page.get_by_label("Description").fill("Start with the basics.")
        for position, name in enumerate(("Extension", "Browser course"), 1):
            page.get_by_label(f"Include {name}").check()
            page.get_by_label(f"Position of {name}").fill(str(position))
        page.get_by_role("button", name="Create", exact=True).click()
        expect(page.locator(".badge-draft")).to_be_visible()
        courses = page.locator(".curriculum-course-title")
        expect(courses).to_have_text(["Extension", "Browser course"])

        page.get_by_role("link", name="Edit curriculum").click()
        page.get_by_label("Title", exact=True).fill("Published pathway")
        page.get_by_label("Position of Extension").fill("3")
        page.locator("input[name=published]").check()
        page.get_by_role("button", name="Save", exact=True).click()
        expect(courses).to_have_text(["Browser course", "Extension"])
        expect(page.locator(".badge-draft")).to_have_count(0)

        page.goto("/curricula")
        page.locator(".mode-toggle-label").click()
        expect(page.locator(".mode-toggle-label")).to_have_attribute("data-mode", "student")
        page.locator(".curriculum-card").filter(has_text="Published pathway").click()
        expect(page.get_by_role("link", name="Edit curriculum")).to_have_count(0)
        expect(courses).to_have_text(["Browser course", "Extension"])
        page.get_by_role("link", name="Browser lesson").first.click()
        expect(page).to_have_url(f"{site}/view_lesson/{lesson}")


@pytest.fixture
def capitals(app, site):
    with app.app_context():
        import_deck_data("caps", {"name": "Capitals", "cards": CAPITALS})


def start_quiz(page, mode):
    page.goto("/quizzes")
    page.locator(".quiz-deck-card").filter(has_text="Capitals").get_by_role(
        "button", name=mode, exact=True).click()
    expect(page.locator("#question")).to_have_text(re.compile("^(Ohio|Texas|Utah)$"))


def test_multiple_choice_retry_and_summary(site, capitals, request):
    with signed_in(site, request) as page:
        start_quiz(page, "Multiple choice")
        question = page.locator("#question")
        first = question.inner_text()
        page.locator("#tour-launch").click()
        expect(page.locator("#tour-title")).to_have_text("Follow your attempt")
        page.keyboard.press("ArrowRight")
        expect(page.locator("#tour-title")).to_have_text("Answer the prompt")
        page.keyboard.press("Escape")
        expect(question).to_have_text(first)
        options = page.locator("#options button")
        options.filter(has_not_text=CAPITALS[first]).first.click()
        expect(page.locator("#result")).to_contain_text("Not quite")
        expect(page.locator("[data-stat=total_cards_in_deck]")).to_have_text("4")
        pending = question.inner_text()
        page.goto("/quizzes")
        page.locator(".quiz-continue").filter(has_text="Capitals").click()
        expect(question).to_have_text(pending)
        expect(page.locator("[data-stat=total_incorrect]")).to_have_text("1")
        # Wait for the counter even if a repeated prompt has identical text.
        for correct in range(1, 5):
            options.filter(has_text=CAPITALS[question.inner_text()]).click()
            expect(page.locator("[data-stat=total_correct]")).to_have_text(str(correct))
        expect(page.locator("#score")).to_have_text("4 of 5 answers correct (80%).")
        expect(page.locator("#missed")).to_contain_text(first)
        page.reload()
        expect(page.locator("#score")).to_contain_text("80%")
        page.goto("/quizzes")
        expect(page.locator(".quiz-deck-card")).to_contain_text("80% of 5 answers correct")


@pytest.mark.parametrize("miss", [False, True], ids=["remembered", "forgotten"])
def test_spaced_review_only_due_card(app, site, capitals, request, miss):
    with signed_in(site, request) as page:
        start_quiz(page, "Type the answer")
        for correct in range(1, 4):
            answer = CAPITALS[page.locator("#question").inner_text()]
            page.locator("#answer").fill(answer.lower())
            page.locator("#answer").press("Enter")
            expect(page.locator("[data-stat=total_correct]")).to_have_text(str(correct))
        expect(page.locator("#score")).to_contain_text("100%")
        page.goto("/quizzes")
        panel = page.locator("#review")
        expect(panel).to_contain_text("Nothing due right now")

        # Move one deadline instead of waiting a day or mocking the scheduler.
        with app.app_context():
            rows = {r.card.front: r for r in CardReview.query.all()}
            assert set(rows) == set(CAPITALS)
            assert all(r.reps == 1 for r in rows.values())
            rows["Ohio"].due_at = datetime.utcnow() - timedelta(minutes=1)
            db.session.commit()
        page.reload()
        expect(panel).to_contain_text("1 card due")
        panel.get_by_role("button", name="Review: Multiple choice").click()
        expect(page.locator("#question")).to_have_text("Ohio")
        choices = page.locator("#options button")
        expect(choices).to_have_count(3)
        if miss:
            choices.filter(has_not_text="Columbus").first.click()
            expect(page.locator("#result")).to_contain_text("Not quite")
            choices.filter(has_text="Columbus").click()
            expect(page.locator("[data-stat=total_correct]")).to_have_text("1")
        choices.filter(has_text="Columbus").click()
        score = "2 of 3 answers correct (67%)." if miss else "1 of 1 answers correct (100%)."
        expect(page.locator("#score")).to_have_text(score)
        page.goto("/quizzes")
        expect(panel).to_contain_text("Nothing due right now")
        expect(panel).to_contain_text("Next card due")
        with app.app_context():
            rows = {r.card.front: r for r in CardReview.query.all()}
            ohio = rows["Ohio"]
            delay = ohio.due_at - ohio.last_reviewed_at
            if miss:
                # Same-run retries must not advance the schedule.
                assert ohio.reps == 0 and ohio.lapses == 1
                assert delay == timedelta(minutes=10)
            else:
                assert ohio.reps == 2 and ohio.lapses == 0
                assert delay == timedelta(days=3)
            assert rows["Texas"].reps == rows["Utah"].reps == 1


def test_authoring_forms_round_trip(site, request):
    with signed_in(site, request) as page:
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("/dashboard")
        page.locator(".mode-toggle-label").click()
        expect(page.locator(".mode-toggle-label")).to_have_attribute("data-mode", "teacher")
        page.goto("/create_course")
        expect(page.locator("#title")).to_have_value("")
        page.fill("#title", "Field biology")
        page.fill("#description", "Field methods")
        page.fill("#overview", "**Observation**")
        page.click("#toggle-preview")
        expect(page.locator("#markdown-preview strong")).to_have_text("Observation")
        page.click('[data-tab="prerequisites"]')
        page.locator('[name="requirements[]"]').first.fill("Algebra")
        page.get_by_role("button", name="Publish Course").click()
        page.wait_for_url("**/list_courses")
        expect(page.locator(".course-status")).to_contain_text("Published")
        page.get_by_title("View Course").first.click()
        page.locator('a[href*="create_module"]').first.click()
        expect(page.locator("#course_id option:checked")).to_have_text("Field biology")
        page.fill("#title", "Habitats")
        page.fill("#description", "Field sites")
        page.click("#add-outcome")
        outcomes = page.locator('[name="learning_outcomes[]"]')
        expect(outcomes).to_have_count(2)
        page.locator(".remove-objective").first.click()
        outcomes.fill("Identify habitats")
        page.click('[data-tab="resources"]')
        page.fill("#resources", "**Field guide**")
        page.click("#toggle-preview")
        expect(page.locator("#markdown-preview strong")).to_have_text("Field guide")
        page.click(".save-btn")
        page.wait_for_url("**/list_modules")
        page.locator(".lesson-title").first.click()
        expect(outcomes).to_have_value("Identify habitats")
        page.get_by_text("Create New Lesson", exact=True).click()
        expect(page.locator("#module_id option:checked")).to_have_text("Habitats")
        page.fill("#title", "Wetlands")
        page.fill("#overview", "Visit a marsh")
        page.fill("#content", "Observe")
        page.click('[data-tab="examples"]')
        page.fill("#examples", "A bog")
        page.fill("#tags", "water, soil")
        for name in ("omit.pdf", "marsh.pdf"):
            page.set_input_files("#attachment_files", {"name": name, "mimeType": "application/pdf",
                                                      "buffer": b"handout"})
        page.locator(".attachment-item").first.get_by_text("Remove").click()
        page.click(".save-btn")
        page.wait_for_url("**/edit_lesson/*")
        expect(page.locator(".attachment-name")).to_have_text("marsh.pdf")
        page.get_by_label("Remove marsh.pdf").click()
        expect(page.locator("#examples")).to_have_value("A bog")
        expect(page.locator("#tags")).to_have_value("water, soil")
        expect(page.locator("#bloom-modal")).to_have_count(0)
        page.fill("#content", "Observe carefully")
        page.click(".publish-btn")
        expect(page.locator(".status-display")).to_contain_text("Published")
        page.reload()
        expect(page.locator("#content")).to_have_value("Observe carefully")
        expect(page.locator(".attachment-name")).to_have_count(0)
        assert not errors


def test_course_draft_review_and_undo(app, site, request, monkeypatch):
    import json
    from types import SimpleNamespace
    from unittest.mock import Mock

    monkeypatch.setattr("utils.api_key_manager.get_user_api_key", lambda sub: "mock-key")
    factory = Mock()
    monkeypatch.setattr("lib.generation.client.OpenAI", factory)
    create = factory.return_value.responses.create
    create.return_value = SimpleNamespace(status="completed", output=[], output_text=json.dumps({
        "objectives": ["Compare two habitats", "Identify a wetland"],
        "estimated_hours": 24, "requirements": ["Basic ecology"],
        "rationale": "For field researchers", "overview": "## Getting started",
    }))
    with signed_in(site, request) as page:
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("/create_course")
        expect(page.locator("#draft-course")).to_have_count(0)
        page.locator(".mode-toggle-label").click()
        expect(page.locator(".mode-toggle-label")).to_have_attribute("data-mode", "teacher")
        page.goto("/create_course")
        page.click("#draft-course")
        expect(page.locator("#title")).to_be_focused()
        page.fill("#title", "Wetlands")
        page.fill("#description", "Written by hand")
        page.click("#draft-course")
        expect(page.locator('#magic-fields [value="description"]')).not_to_be_checked()
        page.fill("#magic-instructions", "Focus on marshes")
        page.click("#magic-generate")
        expect(page.locator("#magic-review")).to_be_visible()
        assert json.loads(create.call_args.kwargs["input"])["author_guidance"] == "Focus on marshes"
        expect(page.locator("#estimated_hours")).to_have_value("")
        page.get_by_label("Identify a wetland").uncheck()
        page.click("#magic-apply")
        expect(page.locator("#description")).to_have_value("Written by hand")
        expect(page.locator("#estimated_hours")).to_have_value("24")
        expect(page.locator('[name="objectives[]"]')).to_have_value("Compare two habitats")
        expect(page.locator('[name="requirements[]"]')).to_have_value("Basic ecology")
        with app.app_context():
            assert Course.query.count() == 0
        page.fill("#rationale", "My new edit")
        page.click("#magic-undo")
        expect(page.locator("#rationale")).to_have_value("My new edit")
        expect(page.locator("#estimated_hours")).to_have_value("")
        expect(page.locator('[name="objectives[]"]')).to_have_value("")
        page.click("#draft-course")
        page.locator('#magic-fields [value="rationale"]').check()
        page.click("#magic-generate")
        page.click("#magic-apply")
        page.get_by_role("button", name="Create Course", exact=True).click()
        page.wait_for_url("**/list_courses")
        page.get_by_title("Edit Course").first.click()
        expect(page.locator('[name="objectives[]"]')).to_have_count(2)
        expect(page.locator("#overview")).to_have_value("## Getting started")
        create.return_value.output_text = json.dumps({"description": "Revised <b>description</b>"})
        page.click('[data-draft="description"]')
        page.click("#magic-generate")
        expect(page.locator("#magic-review")).to_contain_text("Revised <b>description</b>")
        expect(page.locator("#magic-review b")).to_have_count(0)
        page.click("#magic-close")
        expect(page.locator("#description")).to_have_value("Written by hand")
        page.click('[data-draft="description"]')
        page.click("#magic-generate")
        page.click("#magic-apply")
        expect(page.locator("#description")).to_have_value("Revised <b>description</b>")
        page.reload()
        expect(page.locator("#description")).to_have_value("Written by hand")
        create.return_value.status = "incomplete"
        page.click('[data-draft="objectives"]')
        page.click("#magic-generate")
        expect(page.locator("#magic-message")).to_contain_text("stopped early")
        expect(page.locator('[name="objectives[]"]')).to_have_count(2)
        create.return_value.status = "completed"
        create.return_value.output_text = json.dumps({"objectives": ["Compare two habitats", "Measure pH"]})
        page.click("#magic-generate")
        expect(page.locator("#magic-suggestions input")).to_have_count(1)
        page.click("#magic-apply")
        expect(page.locator('[name="objectives[]"]')).to_have_count(3)
        expect(page.locator('[name="objectives[]"]').last).to_have_value("Measure pH")
        page.click("#magic-undo")
        expect(page.locator('[name="objectives[]"]')).to_have_count(2)
        assert create.call_count == 6
        assert not errors


def test_module_draft_create_edit_and_undo(app, site, request, monkeypatch):
    import json
    from types import SimpleNamespace
    from unittest.mock import Mock

    with app.app_context():
        db.session.add_all([Course(title="Ecology", objectives='["Compare ecosystems"]'),
                            Course(title="Geography")])
        db.session.commit()
    monkeypatch.setattr("utils.api_key_manager.get_user_api_key", lambda sub: "mock-key")
    factory = Mock()
    monkeypatch.setattr("lib.generation.client.OpenAI", factory)
    create = factory.return_value.responses.create
    create.return_value = SimpleNamespace(status="completed", output=[], output_text=json.dumps({
        "description": "Study marshes", "learning_outcomes": ["Map a marsh", "Measure water depth"],
        "overview": "## Marshes", "resources": "**Field guide**", "assessment": "Draw a map",
    }))
    with signed_in(site, request) as page:
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("/create_module")
        expect(page.locator("#draft-module")).to_have_count(0)
        page.locator(".mode-toggle-label").click()
        expect(page.locator(".mode-toggle-label")).to_have_attribute("data-mode", "teacher")
        page.goto("/create_module")
        page.fill("#title", "Wetlands")
        page.click("#draft-module")
        expect(page.locator("#course_id")).to_be_focused()
        page.select_option("#course_id", label="Ecology")
        page.fill("#tags", "fieldwork, water")
        page.click("#draft-module")
        page.fill("#magic-instructions", "Include a field trip")
        page.click("#magic-generate")
        expect(page.locator("#magic-review")).to_be_visible()
        prompt = json.loads(create.call_args.kwargs["input"])
        assert prompt["course"]["objectives"] == ["Compare ecosystems"]
        assert prompt["module"]["tags"] == ["fieldwork", "water"]
        assert prompt["author_guidance"] == "Include a field trip"
        page.get_by_label("Measure water depth").uncheck()
        page.click("#magic-apply")
        outcomes = page.locator('[name="learning_outcomes[]"]')
        expect(outcomes).to_have_value("Map a marsh")
        expect(page.locator("#assessment")).to_have_value("Draw a map")
        with app.app_context():
            assert Module.query.count() == 0
        page.click(".save-btn")
        page.wait_for_url("**/list_modules")
        page.locator(".lesson-title").first.click()
        expect(page.locator("#resources")).to_have_value("**Field guide**")
        page.select_option("#course_id", label="Geography")
        create.return_value.output_text = json.dumps({"learning_outcomes": ["map a MARSH", "Plot contours"]})
        page.click('[data-draft="learning_outcomes"]')
        page.click("#magic-generate")
        expect(page.locator("#magic-suggestions input")).to_have_count(1)
        assert json.loads(create.call_args.kwargs["input"])["course"]["title"] == "Geography"
        page.click("#magic-apply")
        expect(outcomes.last).to_have_value("Plot contours")
        page.click("#magic-undo")
        expect(outcomes).to_have_value("Map a marsh")
        page.click('[data-tab="assessment"]')
        create.return_value.output_text = json.dumps({"assessment": "Compare two maps"})
        page.click('[data-draft="assessment"]')
        page.click("#magic-generate")
        page.click("#magic-apply")
        expect(page.locator("#assessment")).to_have_value("Compare two maps")
        page.fill("#assessment", "Keep my manual change")
        page.click("#magic-undo")
        expect(page.locator("#assessment")).to_have_value("Keep my manual change")
        page.reload()
        expect(page.locator("#assessment")).to_have_value("Draw a map")
        expect(page.locator("#course_id option:checked")).to_have_text("Ecology")
        assert create.call_count == 3 and not errors


def test_lesson_draft_review_duration_and_content_save(app, site, request, monkeypatch):
    import json
    from types import SimpleNamespace
    from unittest.mock import Mock

    with app.app_context():
        course = Course(title="Earth science", objectives='["Interpret observations"]')
        db.session.add_all([Module(title="Weather", course=course, learning_outcomes='["Read a forecast"]'),
                            Module(title="Climate", course=course)])
        db.session.commit()
    monkeypatch.setattr("utils.api_key_manager.get_user_api_key", lambda sub: "mock-key")
    factory = Mock()
    monkeypatch.setattr("lib.generation.client.OpenAI", factory)
    create = factory.return_value.responses.create
    create.return_value = SimpleNamespace(status="completed", output=[], output_text=json.dumps({
        "overview": "Understand rain", "content": "## Rainfall", "examples": "**A storm**",
        "exercises": "Read the chart", "duration_minutes": 95,
    }))
    with signed_in(site, request) as page:
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("/dashboard")
        page.locator(".mode-toggle-label").click()
        expect(page.locator(".mode-toggle-label")).to_have_attribute("data-mode", "teacher")
        page.goto("/create_lesson")
        page.fill("#title", "Rain")
        page.click("#draft-lesson")
        expect(page.locator("#module_id")).to_be_focused()
        page.select_option("#module_id", label="Weather")
        page.fill("#tags", "storms, water")
        page.click("#draft-lesson")
        expect(page.locator("#magic-fields input:checked")).to_have_count(5)
        page.fill("#magic-instructions", "Use metric units")
        page.click("#magic-generate")
        expect(page.locator("#magic-suggestions")).to_contain_text("1 h 35 min")
        prompt = json.loads(create.call_args.kwargs["input"])
        assert prompt["module"]["learning_outcomes"] == ["Read a forecast"]
        assert prompt["lesson"]["tags"] == ["storms", "water"]
        assert prompt["author_guidance"] == "Use metric units"
        page.get_by_label("Use Exercises").uncheck()
        page.click("#magic-apply")
        expect(page.locator("#estimated_hours")).to_have_value("1")
        expect(page.locator("#estimated_minutes")).to_have_value("35")
        expect(page.locator("#exercises")).to_have_value("")
        expect(page.locator("#examples")).to_have_value("**A storm**")
        expect(page.locator("#content")).to_have_value("## Rainfall")
        with app.app_context():
            assert Lesson.query.count() == 0
        page.click("#toggle-preview")
        expect(page.locator("#markdown-preview h2")).to_have_text("Rainfall")
        page.click(".save-btn")
        page.wait_for_url("**/edit_lesson/*")
        expect(page.locator("#estimated_minutes")).to_have_value("35")
        page.click("#draft-lesson")
        expect(page.locator("#magic-fields input:checked")).to_have_count(1)
        page.click("#magic-close")
        create.return_value.output_text = '{"duration_minutes": 120}'
        page.click('[data-draft="duration_minutes"]')
        page.click("#magic-generate")
        page.click("#magic-apply")
        expect(page.locator("#estimated_minutes")).to_have_value("0")
        page.click("#magic-undo")
        expect(page.locator("#estimated_hours")).to_have_value("1")
        expect(page.locator("#estimated_minutes")).to_have_value("35")
        page.select_option("#module_id", label="Climate")
        page.fill("#overview", "Unsaved guidance")
        page.click('[data-tab="examples"]')
        create.return_value.status = "incomplete"
        page.click('[data-draft="examples"]')
        page.click("#magic-generate")
        expect(page.locator("#magic-message")).to_contain_text("stopped early")
        expect(page.locator("#examples")).to_have_value("**A storm**")
        create.return_value.status = "completed"
        create.return_value.output_text = '{"examples": "Measure 5 mm"}'
        page.click("#magic-generate")
        page.click("#magic-apply")
        prompt = json.loads(create.call_args.kwargs["input"])
        assert prompt["module"]["title"] == "Climate"
        assert prompt["lesson"]["overview"] == "Unsaved guidance"
        assert prompt["requested_fields"] == ["examples"]
        expect(page.locator("#content-status")).to_contain_text("Unsaved")
        page.click("#save-lesson-content")
        expect(page.locator("#content-status")).to_contain_text("All three content tabs saved")
        page.reload()
        expect(page.locator("#examples")).to_have_value("Measure 5 mm")
        expect(page.locator("#overview")).to_have_value("Understand rain")
        expect(page.locator("#module_id option:checked")).to_have_text("Weather")
        assert create.call_count == 4 and not errors


def test_objective_and_question_drafts(app, site, lesson, request, monkeypatch):
    import json
    from types import SimpleNamespace
    from unittest.mock import Mock
    from models.curriculum import LearningObjective
    from models.quiz import DeckCard
    from models.user import User

    def reply(data):
        return SimpleNamespace(status="completed", output=[], output_text=json.dumps(data))

    question = dict(question="Which is an integer?", choices=dict(A="2", B="True", C="2.5", D="None"),
                    correct=["A"], explanation="2 has type int.")
    factory = Mock()
    monkeypatch.setattr("lib.generation.client.OpenAI", factory)
    monkeypatch.setattr("utils.api_key_manager.get_user_api_key", lambda sub: "mock")
    create = factory.return_value.responses.create
    create.side_effect = [
        reply(dict(statement="Classify Python values", acceptance_criteria="Classify four values.", estimated_minutes=12)),
        reply(dict(questions=[question])),
        reply(dict(choice_B="False", choice_C="3.1", choice_D="a string")),
        reply(dict(explanation="Whole numbers are integers.")),
        reply(dict(question="Which is a float?", choices=dict(A="True", B="0.5", C="2", D="None"),
                   correct=["B"], explanation="0.5 has type float.")),
    ]
    with signed_in(site, request) as page:
        errors = []
        page.on("pageerror", lambda error: errors.append(error.stack))
        with app.app_context():
            User.query.one().encrypted_api_key = "mock"
            db.session.get(Lesson, lesson).content = "Python distinguishes int, float and bool. " * 12
            db.session.commit()
        page.goto("/dashboard")
        page.locator(".mode-toggle-label").click()
        expect(page.locator(".mode-toggle-label")).to_have_attribute("data-mode", "teacher")
        page.goto(f"/lessons/{lesson}/objectives")
        page.click("#add [data-action=objective]")
        expect(page.locator("#add [name=blooms_level]")).to_be_focused()
        page.select_option("#add [name=blooms_level]", "apply")
        page.click("#add [data-action=objective]")
        page.click("#magic-generate")
        page.locator('#magic-suggestions input[value="estimated_minutes"]').uncheck()
        page.click("#magic-apply")
        expect(page.locator("#add [name=estimated_minutes]")).to_have_value("")
        expect(page.locator("#add [name=statement]")).to_have_value("Classify Python values")
        with app.app_context():
            assert not LearningObjective.query.count()
        page.click("#add button[type=submit]")
        expect(page.locator(".objective-number")).to_have_count(1)
        page.goto(f"/view_lesson/{lesson}")
        page.select_option(".quiz-generate [name=objective_id]", index=1)
        page.click(".quiz-generate [type=submit]")
        page.wait_for_url("**/quizzes/*/edit")
        page.locator("#tour-launch").click()
        for title in ("Check visibility", "Identify the deck", "Verify every answer",
                      "Refine a question", "Try the saved questions"):
            expect(page.locator("#tour-title")).to_have_text(title)
            page.locator("#tour-next").click()
        expect(page.locator("#tour-title")).to_have_text("Publish when ready")
        page.locator("#tour-next").click()
        expect(page.locator(".quiz-edit-status")).to_contain_text("Draft")
        card = page.locator(".quiz-edit-card").first
        expect(card.locator("[name=objective_id] option:checked")).to_contain_text("Classify Python values")
        card.locator("[name=choice_A]").fill("42")
        card.locator("[data-action=distractors]").click()
        page.click("#magic-generate")
        page.click("#magic-apply")
        expect(card.locator("[name=choice_A]")).to_have_value("42")
        expect(card.locator("[name=choice_B]")).to_have_value("False")
        card.locator("[data-undo]").click()
        expect(card.locator("[name=choice_B]")).to_have_value("True")
        card.locator("[data-action=explanation]").click()
        page.click("#magic-generate")
        page.click("#magic-apply")
        expect(card.locator("[name=explanation]")).to_have_value("Whole numbers are integers.")
        card.locator("[data-action=replace]").click()
        page.click("#magic-generate")
        page.click("#magic-apply")
        expect(card.locator("[value=B][name=correct]")).to_be_checked()
        expect(card.locator("[value=A][name=correct]")).not_to_be_checked()
        with app.app_context():
            assert DeckCard.query.one().front == question["question"]
        card.get_by_role("button", name="Save", exact=True).click()
        expect(page.locator(".flash-success")).to_contain_text("Question saved")
        with app.app_context():
            assert DeckCard.query.one().correct == ["B"]
            assert DeckCard.query.one().objective_id == LearningObjective.query.one().id
        assert create.call_count == 5
        assert not errors, "\n".join(errors)


def test_curriculum_draft_and_sequence(app, site, lesson, request, monkeypatch):
    import json
    from types import SimpleNamespace
    from unittest.mock import Mock

    from lib.edu.graph import add_prerequisite

    with app.app_context():
        intro = Course.query.one()
        advanced = Course(title="Advanced", published=True)
        db.session.add(advanced)
        add_prerequisite(advanced, intro)
        db.session.commit()
        intro_id, advanced_id = intro.id, advanced.id

    factory = Mock()
    monkeypatch.setattr("lib.generation.client.OpenAI", factory)
    monkeypatch.setattr("utils.api_key_manager.get_user_api_key", lambda sub: "mock-key")
    create = factory.return_value.responses.create
    create.return_value = SimpleNamespace(status="completed", output=[], output_text=json.dumps({
        "description": "Build a browser.",
        "courses": [{"course_id": advanced_id, "reason": "Capstone"},
                    {"course_id": intro_id, "reason": "Foundations"}],
    }))
    with signed_in(site, request) as page:
        page.goto("/curricula")
        page.locator(".mode-toggle-label").click()
        page.get_by_role("link", name="New curriculum").click()
        page.get_by_label("Title", exact=True).fill("Web")
        page.get_by_label("Include Advanced").check()
        position = page.get_by_label("Position of Advanced")
        position.fill("7")
        page.locator("#draft-curriculum").click()
        page.locator("#magic-generate").click()
        expect(page.locator(".course-preview li").first).to_contain_text("Foundations")
        intro_box = page.get_by_label("Include Browser course")
        expect(intro_box).not_to_be_checked()
        page.locator("#magic-apply").click()
        expect(intro_box).to_be_checked()
        expect(position).to_have_value("2")
        summary = page.get_by_label("Description")
        expect(summary).to_have_value("Build a browser.")
        summary.fill("My own text")
        page.locator("#magic-undo").click()
        expect(summary).to_have_value("My own text")
        expect(position).to_have_value("7")
        expect(intro_box).not_to_be_checked()
        page.get_by_role("button", name="Create", exact=True).click()
        page.get_by_role("link", name="Edit curriculum").click()
        monkeypatch.setattr("utils.api_key_manager.get_user_api_key", lambda sub: None)
        page.locator("#sequence-courses").click()
        expect(page.locator("#magic-message")).to_contain_text("Browser course")
        page.locator(".course-preview").get_by_label("Browser course").check()
        expect(page.locator("#magic-message")).to_be_empty()
        page.locator("#magic-apply").click()
        expect(position).to_have_value("2")
        page.get_by_role("button", name="Save", exact=True).click()
        expect(page.locator(".curriculum-course-title")).to_have_text(["Browser course", "Advanced"])
        create.assert_called_once()


def test_navigation_tour(site, request):
    with signed_in(site, request) as page:
        page.goto("/dashboard")
        launch = page.locator("#tour-launch")
        dialog = page.locator("#tour-dialog")
        expect(page.locator("#tour-welcome")).to_be_visible()
        launch.click()
        expect(dialog).to_be_visible()
        expect(page.locator("#tour-title")).to_be_focused()
        expect(page.locator("#tour-highlight")).to_be_visible()
        with page.expect_response(lambda r: r.url.endswith("/onboarding/progress")
                                  and r.request.post_data_json["step"] == "curricula") as saved:
            page.keyboard.press("ArrowRight")
        assert saved.value.ok
        page.keyboard.press("Escape")
        expect(dialog).not_to_be_visible()
        expect(launch).to_be_focused()
        page.reload()
        expect(launch).to_have_text("Resume tour")
        launch.click()
        expect(page.locator("#tour-count")).to_have_text("Step 2 of 5")
        page.locator("#tour-back").click()
        expect(page.locator("#tour-count")).to_have_text("Step 1 of 5")
        for _ in range(4):
            page.locator("#tour-next").click()
        with page.expect_response(lambda r: r.url.endswith("/onboarding/progress")
                                  and r.request.post_data_json["status"] == "completed") as saved:
            page.get_by_role("button", name="Finish", exact=True).click()
        assert saved.value.ok
        page.reload()
        expect(launch).to_have_text("Replay tour")
        launch.click()
        expect(page.locator("#tour-count")).to_have_text("Step 1 of 5")
        page.locator("#tour-pause").click()
        expect(launch).to_have_text("Resume tour")
        page.locator(".mode-toggle-label").click()
        expect(page.locator("#tour-welcome")).to_contain_text("teacher mode")
        with page.expect_response("**/onboarding/progress") as saved:
            page.locator("#tour-dismiss").click()
        assert saved.value.ok
        page.reload()
        expect(page.locator("#tour-welcome")).not_to_be_visible()
        expect(launch).to_have_text("Replay tour")


def test_tour_hidden_targets_and_failed_checkpoint(site, request):
    with signed_in(site, request) as page:
        page.set_viewport_size({"width": 720, "height": 660})
        page.goto("/dashboard")
        page.route("**/api/onboarding/progress", lambda route: route.abort())
        page.locator("#tour-launch").click()
        expect(page.locator("#tour-count")).to_have_text("Step 1 of 4")
        page.keyboard.press("ArrowRight")
        expect(page.locator("#tour-title")).to_have_text("Personalize your workspace")
        page.keyboard.press("ArrowLeft")
        expect(page.locator("#tour-count")).to_have_text("Step 1 of 4")
        page.locator("#tour-skip").click()
        expect(page.locator("#tour-status")).to_contain_text("could not be saved")
        expect(page.locator("#tour-launch")).to_be_focused()


def test_contextual_tours(site, lesson, request):
    with signed_in(site, request) as page:
        def open_tour(path, name, first):
            response = page.goto(path)
            assert response.ok
            expect(page.locator("#tour-welcome")).to_contain_text(name)
            with page.expect_response("**/api/onboarding/progress") as saved:
                page.locator("#tour-launch").click()
            assert saved.value.ok
            expect(page.locator("#tour-title")).to_have_text(first)
            page.locator("#tour-pause").click()

        open_tour(f"/view_lesson/{lesson}", "Studying a lesson", "Explore a lesson")
        open_tour("/settings", "Account setup", "Optional AI features")
        expect(page.locator(".mode-toggle-label")).to_have_attribute("data-mode", "student")
        open_tour("/calendar", "Planning study time", "Plan a session")
        open_tour("/practice", "Practice session", "Recall before rereading")
        open_tour("/quizzes", "Quiz library", "Review due cards")
        page.goto(f"/view_lesson/{lesson}")
        expect(page.locator("#tour-launch")).to_have_text("Resume tour")
        page.locator(".mode-toggle-label").click()
        page.wait_for_url("**/edit_lesson/*")
        expect(page.locator("#tour-welcome")).to_contain_text("Lesson editor")
        page.goto(f"/view_lesson/{lesson}")
        expect(page.locator("#tour-welcome")).to_contain_text("Preparing a lesson")
        page.locator("#tour-launch").click()
        expect(page.locator("#tour-title")).to_have_text("Check the student experience")
        page.locator("#tour-next").click()
        expect(page.locator("#tour-title")).to_have_text("Define what counts as success")
        page.locator("#tour-next").click()
        expect(page.locator("#tour-title")).to_have_text("Create a draft quiz")
        page.locator("#tour-skip").click()
        open_tour("/settings", "Account setup", "Optional AI features")
        expect(page.locator(".mode-toggle-label")).to_have_attribute("data-mode", "teacher")
        open_tour("/create_course", "Course editor", "Give it a clear title")
        open_tour("/create_module", "Module editor", "Give it a clear title")
        open_tour("/create_lesson", "Lesson editor", "Give it a clear title")
        page.goto(f"/edit_lesson/{lesson}")
        expect(page.locator("#tour-launch")).to_have_text("Resume tour")
        open_tour("/curricula/new", "Curriculum editor", "Give it a clear title")
        open_tour(f"/lessons/{lesson}/objectives", "Learning objectives", "Define an observable outcome")
