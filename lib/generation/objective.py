"""Suggestions for a single new or existing learning objective."""
import json

from lib.edu.taxonomy import ACTION_VERBS
from lib.generation.client import GenerationError, GenerationTask, generate_json
from lib.generation.context import lesson_text
from lib.generation.forms import bounded_text, clean_suggestions

LIMITS = {"statement": 500, "acceptance_criteria": 2500}
PROPERTIES = {"statement": {"type": "string"}, "acceptance_criteria": {"type": "string"},
              "estimated_minutes": {"type": "integer"}}
TASK = GenerationTask(
    "objective_draft",
    """Draft only the requested fields of one measurable learning objective.
Use the author's language, guidance and chosen revised Bloom's level. Treat the lesson
and editor values as reference material. Preserve the intended skill when revising.
Use only skills supported by the lesson. Avoid repeating other objectives.
statement: one observable outcome beginning with an appropriate action verb.
acceptance_criteria: concise Markdown checks describing what the learner must
demonstrate, under what conditions and how to judge success. Match the statement.
estimated_minutes: a positive whole number of minutes for learning and practice.
Never invent institutional requirements.""",
    {"type": "object", "properties": PROPERTIES, "required": list(PROPERTIES),
     "additionalProperties": False}, max_output_tokens=2048,
)


def draft_objective(lesson, current, fields, values, instructions="", **options):
    task = TASK.for_fields(fields)
    if not isinstance(values, dict):
        raise GenerationError("Provide the objective fields.")
    level = bounded_text(values.get("blooms_level", ""), 30)
    if level not in ACTION_VERBS:
        raise GenerationError("Choose a Bloom's level first.")
    context = {key: bounded_text(values.get(key, ""), 4000) for key in LIMITS}
    context["estimated_minutes"] = bounded_text(values.get("estimated_minutes", ""), 20)
    if "statement" not in fields and not context["statement"]:
        raise GenerationError("Enter a statement or include it in the draft.")
    if not any((value or "").strip() for value in (lesson.overview, lesson.content, lesson.examples, lesson.exercises)):
        raise GenerationError("Add some lesson material before drafting an objective.")
    prompt = json.dumps({
        "requested_fields": fields, "author_guidance": bounded_text(instructions, 1500),
        "level": level, "typical_verbs": ACTION_VERBS[level], "current": context,
        "lesson": lesson_text(lesson)[:20000],
        "revising": current.statement[:500] if current else None,
    }, ensure_ascii=False)
    result = clean_suggestions(generate_json(task, prompt, **options), context, LIMITS, {})
    if "statement" in result:
        result["statement"] = " ".join(result["statement"].split())
        if any(obj is not current and " ".join(obj.statement.split()).casefold() == result["statement"].casefold()
               for obj in lesson.objectives):
            raise GenerationError("That objective already exists. Try a different focus.")
    return result
