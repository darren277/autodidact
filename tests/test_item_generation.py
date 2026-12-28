import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from lib.generation.client import GenerationError
from lib.generation.objective import draft_objective
from lib.quiz.revision import revise_question

LESSON = SimpleNamespace(title="Numbers", content="A prime has exactly two positive divisors. " * 12,
                         overview=None, examples=None, exercises=None, objectives=[])
CARD = dict(question="Which are primes?", correct=["A", "C"], choice_A="2", choice_B="4",
            choice_C="3", choice_D="6", explanation="Count the divisors.")


def fake(reply):
    client = Mock()
    client.responses.create.return_value = SimpleNamespace(status="completed", output=[], output_text=json.dumps(reply))
    return dict(api_key="mock", model="mock", client=client)


def test_only_wrong_choices_requested():
    reply = {"choice_B": "8", "choice_D": "9"}
    options = fake(reply)
    assert revise_question(LESSON, "distractors", CARD, **options) == reply
    call = options["client"].responses.create.call_args.kwargs
    assert call["text"]["format"]["schema"]["required"] == ["choice_B", "choice_D"]
    assert json.loads(call["input"])["correct"] == ["A", "C"]


@pytest.mark.parametrize("action,changes", [
    ("distractors", {"correct": []}), ("distractors", {"correct": ["A", "B", "C", "D"]}),
    ("explanation", {"choice_C": ""}), ("explanation", {"correct": ["E"]}),
    ("explanation", {"question": ""}), ("publish", {}),
])
def test_bad_card_input_costs_no_call(action, changes):
    options = fake({})
    with pytest.raises(GenerationError):
        revise_question(LESSON, action, {**CARD, **changes}, **options)
    options["client"].responses.create.assert_not_called()


@pytest.mark.parametrize("reply", [
    {"choice_B": "3", "choice_D": "9"}, {"choice_B": "8", "choice_D": " 8 "},
    {"choice_B": "8", "choice_D": "9", "choice_A": "4"}, {"choice_B": "8", "choice_D": ""},
])
def test_bad_distractors_rejected(reply):
    with pytest.raises(GenerationError):
        revise_question(LESSON, "distractors", CARD, **fake(reply))


def test_replacement_validates_question_and_answers():
    reply = dict(question="Pick two primes.", choices=dict(A="3", B="4", C="5", D="6"),
                 correct=["A", "C"], explanation="Count the factors.")
    result = revise_question(LESSON, "replace", CARD, **fake(reply))
    assert result["question"].startswith("Select all that apply:")
    assert result["correct"] == ["A", "C"] and result["choice_D"] == "6"
    with pytest.raises(GenerationError):
        revise_question(LESSON, "replace", CARD, avoid=[result["question"]], **fake(reply))
    with pytest.raises(GenerationError):
        revise_question(LESSON, "replace", CARD, **fake({**reply, "correct": ["X"]}))


def test_objective_criteria_follow_unsaved_statement():
    options = fake({"acceptance_criteria": "Classify five numbers correctly."})
    result = draft_objective(LESSON, None, ["acceptance_criteria"],
                             {"statement": "Classify integers", "blooms_level": "understand"}, **options)
    prompt = json.loads(options["client"].responses.create.call_args.kwargs["input"])
    assert prompt["current"]["statement"] == "Classify integers"
    assert "classify" in prompt["typical_verbs"]
    assert result == {"acceptance_criteria": "Classify five numbers correctly."}


@pytest.mark.parametrize("fields,values", [
    (["statement"], {}), (["code"], {"blooms_level": "apply"}),
    (["acceptance_criteria"], {"blooms_level": "apply"}),
])
def test_invalid_objective_inputs(fields, values):
    options = fake({})
    with pytest.raises(GenerationError):
        draft_objective(LESSON, None, fields, values, **options)
    options["client"].responses.create.assert_not_called()
