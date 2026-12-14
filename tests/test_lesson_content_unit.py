from types import SimpleNamespace

from lib.assistant.prompts import lesson_instructions
from utils.render import markdown_to_html


def test_tutor_context_contains_objectives_and_lesson_content():
    goal = SimpleNamespace(statement="Compare cells", blooms_level="analyze")
    lesson = SimpleNamespace(title="Biology", module=SimpleNamespace(title="Cells"),
                             objectives=[goal], content="A nucleus contains DNA.")
    prompt = lesson_instructions("Base instructions", lesson)
    assert prompt.startswith("Base instructions")
    assert "Title: Biology" in prompt and "Module: Cells" in prompt
    assert "- Compare cells (Bloom's level: analyze)" in prompt
    assert lesson.content in prompt


def test_empty_lesson_context():
    prompt = lesson_instructions("Tutor", SimpleNamespace(title="Draft", content=None))
    assert "Module: Unknown" in prompt and "(no content)" in prompt
    assert "Learning objectives:" not in prompt
    assert markdown_to_html(None) == ""


def test_formatted_content_keeps_links_and_removes_active_html():
    html = markdown_to_html(
        '**Review** [Video: Demo](https://example.org/demo.mp4)\n\n'
        '<script>bad()</script><img src="image.png" onerror="bad()">')
    assert "<strong>Review</strong>" in html
    assert 'href="https://example.org/demo.mp4"' in html
    assert "bad()" not in html and "onerror" not in html and "<script" not in html
