"""Assistant endpoints.

Flow (the browser side is unchanged in shape):

1. ``POST /ask`` (general chat) or ``POST /api/submit_question`` (lesson tutor) validates
   the request and stores a short-lived job in Redis, returning ``{"thread_id": token}``.
2. The browser opens ``GET /stream?channel=<token>`` (EventSource). That request takes
   the job and runs the model, streaming the answer back as it is generated.

Running the model inside the stream request (instead of a background thread publishing
to Redis pub/sub) means no output is lost before the browser starts listening.

Server-sent events:
* default ``message`` event: ``{"delta": "<text>"}`` (JSON, so newlines survive)
* ``complete``: ``{"complete": true, "full_message": "..."}``
* ``failure``: ``{"error": "..."}`` (named so it doesn't collide with EventSource's
  built-in connection ``error`` event)
"""
import json
import logging
import secrets

from flask import Response, jsonify, request, session, stream_with_context

from lib.assistant.main import AssistantError, Conversation, stream_answer
from lib.assistant.prompts import DEFAULT_TUTOR_PROMPT, lesson_instructions
from settings import (ASSISTANT_HISTORY_MESSAGES, ASSISTANT_REASONING_EFFORT, GPT_MODEL_ID,
                      SYSTEM_PROMPT)

logger = logging.getLogger(__name__)

JOB_TTL_SECONDS = 300
NO_KEY_ERROR = "No OpenAI API key configured. Please set your API key in Settings."


def _job_key(token: str) -> str:
    return f"assistant:job:{token}"


def create_job(r, question: str, lesson_id: int | None = None):
    """Queue a question for /stream and return the token response."""
    token = secrets.token_urlsafe(16)
    job = {"sub": session['user']['sub'], "question": question, "lesson_id": lesson_id}
    r.set(_job_key(token), json.dumps(job), ex=JOB_TTL_SECONDS)
    return jsonify({"thread_id": token})


def _user_api_key():
    from utils.api_key_manager import get_user_api_key
    return get_user_api_key(session['user']['sub'])


def ask_route(r):
    """General chat (the /chat page): no lesson context, no saved history."""
    data = request.get_json(silent=True) if request.is_json else request.form
    question = (data or {}).get('question', '').strip()
    if not question:
        return jsonify({"error": "No question provided"}), 400
    if not _user_api_key():
        return jsonify({"error": NO_KEY_ERROR}), 400
    return create_job(r, question)


def _sse(data: dict, event: str | None = None) -> str:
    head = f"event: {event}\n" if event else ""
    return f"{head}data: {json.dumps(data)}\n\n"


def _build_conversation(job: dict):
    """Instructions + prior messages for this job. Returns (conversation, chat or None)."""
    base = SYSTEM_PROMPT or DEFAULT_TUTOR_PROMPT
    lesson_id = job.get("lesson_id")
    if not lesson_id:
        return Conversation(instructions=base, question=job["question"]), None

    from models.lessons import Lesson, Message
    from models.user import User
    lesson = Lesson.query.get(lesson_id)
    if lesson is None:
        raise AssistantError("That lesson no longer exists.")
    user = User.find_by_sub(job["sub"])
    chat = user.get_or_create_chat_history(lesson_id)

    messages = Message.query.filter_by(chat_id=chat.id).order_by(Message.id).all()
    # The current question was saved when it was submitted; it goes in as `question`.
    if messages and messages[-1].message_type == 'user' and messages[-1].content == job["question"]:
        messages = messages[:-1]
    history = [{"role": m.message_type, "content": m.content}
               for m in messages[-ASSISTANT_HISTORY_MESSAGES:]
               if m.message_type in ('user', 'assistant')]
    return Conversation(lesson_instructions(base, lesson), history, job["question"]), chat


def stream_route(r):
    token = request.args.get('channel')
    if not token:
        return Response("Channel parameter is required", status=400)

    raw = r.getdel(_job_key(token))
    job = json.loads(raw) if raw else None

    def failure(message):
        yield _sse({"error": message}, event="failure")

    headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    if job is None or job.get("sub") != session['user']['sub']:
        return Response(failure("This request has expired. Please ask again."),
                        mimetype='text/event-stream', headers=headers)

    api_key = _user_api_key()
    if not api_key:
        return Response(failure(NO_KEY_ERROR), mimetype='text/event-stream', headers=headers)

    def generate():
        full = []
        try:
            conversation, chat = _build_conversation(job)
            for delta in stream_answer(conversation, api_key=api_key, model=GPT_MODEL_ID,
                                       reasoning_effort=ASSISTANT_REASONING_EFFORT):
                full.append(delta)
                yield _sse({"delta": delta})
        except AssistantError as e:
            yield _sse({"error": str(e)}, event="failure")
            return
        except Exception as e:
            logger.exception("Assistant request failed")
            yield _sse({"error": _friendly(e)}, event="failure")
            return

        answer = "".join(full)
        if chat is not None and answer:
            chat.add_message('assistant', answer)
        yield _sse({"complete": True, "full_message": answer}, event="complete")

    return Response(stream_with_context(generate()), mimetype='text/event-stream', headers=headers)


def _friendly(e: Exception) -> str:
    """User-facing text for OpenAI client errors."""
    import openai
    if isinstance(e, openai.AuthenticationError):
        return "OpenAI rejected the API key. Please check it in Settings."
    if isinstance(e, openai.RateLimitError):
        return "OpenAI rate limit or quota reached. Please try again shortly."
    if isinstance(e, openai.NotFoundError):
        return f"The model '{GPT_MODEL_ID}' isn't available to this API key."
    if isinstance(e, openai.APIConnectionError):
        return "Couldn't reach OpenAI. Please try again."
    return "Sorry, something went wrong while answering. Please try again."
