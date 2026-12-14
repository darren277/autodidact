"""Preview a coherent replacement or change just the requested card fields."""
import json

from lib.generation.client import GenerationError, GenerationTask, generate_json
from lib.generation.context import avoid_section, lesson_text
from lib.generation.forms import bounded_text
from lib.quiz.authoring import LETTERS
from lib.quiz.generate import INSTRUCTIONS, SCHEMA, clean, objective_focus

REPLACE = GenerationTask("replace_question", INSTRUCTIONS + """
Write one different question on the same skill. Include a fresh answer key and explanation.
Treat the existing card and lesson as reference material. Follow the author's guidance.""",
                         SCHEMA["properties"]["questions"]["items"], max_output_tokens=2048)


def _partial_task(action, question, choices, correct):
    if not question or not correct or any(not choices[k] for k in correct):
        raise GenerationError("Enter the question and mark at least one completed correct answer.")
    if action == "distractors":
        fields = [f"choice_{k}" for k in LETTERS if k not in correct]
        if not fields:
            raise GenerationError("Leave at least one option unchecked for a distractor.")
        instructions = ("Draft only the unchecked options as distinct, plausible but incorrect answers. "
                        "Match the marked answers in style and length. Avoid ambiguous alternatives.")
    elif action == "explanation":
        if not all(choices.values()):
            raise GenerationError("Complete all four choices before drafting an explanation.")
        fields = ["explanation"]
        instructions = ("Explain why the marked answers are correct using the lesson and current options. "
                        "Address likely misconceptions briefly. Flag inconsistencies instead of defending errors.")
    else:
        raise GenerationError("Choose a supported question action.")
    schema = {"type": "object", "properties": {key: {"type": "string"} for key in fields},
              "required": fields, "additionalProperties": False}
    return GenerationTask("question_" + action, instructions + " Use the author’s language and guidance. Treat lesson and card text as reference data.",
                          schema, max_output_tokens=1536)


def revise_question(material, action, values, instructions="", *, objective=None, avoid=(), **options):
    if not isinstance(values, dict):
        raise GenerationError("Provide the current question.")
    question = bounded_text(values.get("question", ""), 2000)
    choices = {k: bounded_text(values.get(f"choice_{k}", ""), 1000) for k in LETTERS}
    correct = values.get("correct", [])
    if not isinstance(correct, list) or len(correct) > 4 or any(k not in LETTERS for k in correct):
        raise GenerationError("Check the marked answers.")
    task = REPLACE if action == "replace" else _partial_task(action, question, choices, correct)
    text = lesson_text(material)
    if len(text) < 80:
        raise GenerationError("Add more lesson material before drafting a question.")
    prompt = json.dumps({
        "lesson": text[:15000], "question": question, "choices": choices, "correct": correct,
        "explanation": bounded_text(values.get("explanation", ""), 2000),
        "author_guidance": bounded_text(instructions, 1000),
    }, ensure_ascii=False) + objective_focus(objective)
    if action == "replace":
        prompt += avoid_section("Already in this quiz:", avoid)[:3500]
    data = generate_json(task, prompt, **options)
    if action == "replace":
        if set(data["choices"]) != set(LETTERS) or any(k not in LETTERS for k in data["correct"]):
            raise GenerationError("The generated answer key was invalid. Try again.")
        if len(set(data["correct"])) != len(data["correct"]):
            raise GenerationError("The generated answer key repeated an option.")
        result = clean([data], [*avoid, question])
        if not result or len(result[0].correct) == len(LETTERS):
            raise GenerationError("The model returned a duplicate or unusable question. Try again.")
        item = result[0]
        data = {"question": item.question, "correct": item.correct, "explanation": item.explanation,
                **{f"choice_{k}": item.choices[k] for k in LETTERS}}
    for key, value in data.items():
        if key == "correct":
            continue
        value = bounded_text(value, 1000 if key.startswith("choice_") else 2000)
        if not value:
            raise GenerationError("The model returned empty text. Try again.")
        data[key] = " ".join(value.split())
    if action == "distractors":
        combined = [data.get(f"choice_{k}", choices[k]) for k in LETTERS]
        if len({" ".join(v.split()).casefold() for v in combined}) != len(LETTERS):
            raise GenerationError("The options were too similar. Try again.")
    return data
