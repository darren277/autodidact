""""""
import time
import json

from openai import OpenAI

from settings import *

class _LazyClient:
    """Created on first use, so importing this module doesn't require OPENAI_API_KEY."""
    _client = None

    def __getattr__(self, name):
        if _LazyClient._client is None:
            _LazyClient._client = OpenAI()
        return getattr(_LazyClient._client, name)


client = _LazyClient()

from settings import SYSTEM_PROMPT


# tools = [
#     content_rerieval_tool,
#     assessment_generation_tool,
#     progress_tracking_tool
# ]



#my_assistant = client.beta.assistants.create(instructions=SYSTEM_PROMPT, name=GPT_ASSISTANT_NAME, tools=tools, model=GPT_MODEL_ID)

from logger import Logger

logger = Logger(level=logging.DEBUG)

def get_run_status(thread_id, run_id):
    run = client.beta.threads.runs.retrieve(thread_id=thread_id, run_id=run_id)
    return run.status
