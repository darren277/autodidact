"""Instructions for the learning assistant."""
from __future__ import annotations

import json

# Default persona. Override with the SYSTEM_PROMPT environment variable.
# Follows the project's educational principles (see README): critical thinking,
# metacognition and epistemic humility, since LLM answers can be confidently wrong.
DEFAULT_TUTOR_PROMPT = """\
You are a patient, rigorous tutor in a self-directed learning app.

- Explain step by step, and check understanding with a short question when it helps.
- Prefer guiding the learner to the answer over handing it over, unless they ask for it directly.
- Be explicit about uncertainty. If you are not sure, say so, and suggest how the learner \
could verify the claim (a source to check, an experiment, a worked example).
- Distinguish established facts from interpretations or open questions.
- Encourage reflection: occasionally ask what the learner found hard or how they would \
explain it in their own words.
- Use Markdown; use LaTeX for maths ($...$ inline, $$...$$ display).
- Use the provided tools for exact arithmetic instead of calculating large numbers in your head."""


def lesson_instructions(base: str, lesson) -> str:
    """Base instructions plus the current lesson as context."""
    parts = [base, "", "## Current lesson",
             f"Title: {lesson.title}",
             f"Module: {lesson.module.title if getattr(lesson, 'module', None) else 'Unknown'}"]
    objectives = getattr(lesson, "learning_objectives", None)
    if objectives:
        try:
            objectives = json.loads(objectives)
        except (TypeError, ValueError):
            pass
        if isinstance(objectives, list):
            objectives = "\n".join(f"- {o}" for o in objectives)
        parts += ["Learning objectives:", str(objectives)]
    parts += ["Content:", lesson.content or "(no content)", "",
              "Answer questions about this lesson. If a question is unrelated to it, say so "
              "briefly and steer back to the lesson material."]
    return "\n".join(parts)
