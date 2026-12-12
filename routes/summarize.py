""""""
import json

from flask import request, jsonify, session

from lib.completions.main import Completions
from settings import GPT_MODEL_ID


def summarize_route():
    data = request.json

    system_prompt = data.get('systemPrompt', None)
    if not system_prompt:
        return jsonify({"error": "No system prompt provided."})
    from utils.api_key_manager import get_user_api_key
    api_key = get_user_api_key(session['user']['sub']) if 'user' in session else None
    if not api_key:
        return jsonify({"error": "No OpenAI API key configured. Please set your API key in Settings."}), 400
    completions = Completions(GPT_MODEL_ID, system_prompt, api_key=api_key)

    user_notes = data.get('userNotes', None)
    if not user_notes:
        return jsonify({"error": "No user notes provided."})
    user_notes_string = json.dumps(user_notes)
    result = completions.complete(user_notes_string)

    return jsonify(dict(summary=result))
