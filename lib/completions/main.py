""""""
from openai import OpenAI


class Completions:
    """Thin wrapper over Chat Completions.

    The client is created per instance (not at import time) so the app starts without a
    server-wide OPENAI_API_KEY: pass the signed-in user's key, or omit it to fall back to
    the OPENAI_API_KEY environment variable.
    """

    def __init__(self, model: str, system_prompt: str, api_key: str | None = None):
        self.model = model
        self.system_prompt = system_prompt
        self.api_key = api_key

    def complete(self, msg: str):
        client = OpenAI(api_key=self.api_key) if self.api_key else OpenAI()
        all_messages = [{"role": 'system', "content": self.system_prompt}]
        all_messages.append({"role": 'user', "content": msg})
        result = client.chat.completions.create(model=self.model, messages=all_messages)
        content = result.choices[0].message.content
        return content
