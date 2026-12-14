"""Resolve settings for an authorized authoring request, never from submitted fields."""
from lib.generation.client import GenerationError
from settings import ASSISTANT_REASONING_EFFORT, GPT_MODEL_ID


def generation_options(user) -> dict:
    from utils.api_key_manager import get_user_api_key

    key = get_user_api_key(user.sub)
    if not key or not key.strip():
        raise GenerationError("Add your OpenAI API key in Settings to generate content.")
    return {"api_key": key, "model": GPT_MODEL_ID, "reasoning_effort": ASSISTANT_REASONING_EFFORT}
