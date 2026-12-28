"""Bounded educational context for generation prompts."""
from lib.edu.taxonomy import objective_lines

MAX_LESSON_CHARS = 24_000
MAX_AVOID_CHARS = 6_000


def avoid_section(heading: str, entries) -> str:
    """Include complete examples up to the prompt budget. Callers still deduplicate against all."""
    lines = []
    remaining = MAX_AVOID_CHARS
    for entry in entries:
        line = f"\n- {entry}"
        if len(line) <= remaining:
            lines.append(line)
            remaining -= len(line)
    return "\n\n" + heading + "".join(lines) if lines else ""


def lesson_text(lesson) -> str:
    """Lesson material with module and objective context, as plain text."""
    parts = [f"Lesson: {lesson.title}"]
    module = getattr(lesson, "module", None)
    if module is not None and module.title:
        parts.append(f"Module: {module.title}")
    objectives = objective_lines(lesson)
    if objectives:
        parts.append("Learning objectives:\n" + "\n".join(f"- {o}" for o in objectives))
    for label, value in (("Overview", lesson.overview), ("Content", lesson.content),
                         ("Examples", lesson.examples), ("Exercises", lesson.exercises)):
        if value and value.strip():
            parts.append(f"{label}:\n{value.strip()}")
    text = "\n\n".join(parts)
    return text[:MAX_LESSON_CHARS]


def module_material(module, brief: str | None = None):
    """A whole module, shaped like a lesson for `generate_questions` (for module-level quizzes
    such as exams): every lesson's overview and content, and every lesson's objectives.
    `brief` (e.g. the exam's description) goes first, as the overview."""
    from types import SimpleNamespace
    lessons = sorted(module.lessons, key=lambda l: (l.order or 0, l.id))
    sections = []
    for lesson in lessons:
        body = "\n\n".join(v.strip() for v in (lesson.overview, lesson.content) if v and v.strip())
        sections.append(f"### {lesson.title}\n{body}" if body else f"### {lesson.title}")
    return SimpleNamespace(
        title=f"{module.title} (the whole module)", module=None, overview=brief or module.overview,
        content="\n\n".join(sections), examples=None, exercises=None,
        objectives=[o for lesson in lessons for o in lesson.objectives])
