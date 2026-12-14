"""Offline speech tests. No provider credentials or real audio files required."""
import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from lib.tts import main as speech


@pytest.mark.parametrize("model,voice", [("unsupported", "alloy"), ("gpt-4o-mini-tts", "unknown")])
def test_invalid_speech_configuration(model, voice):
    with pytest.raises(ValueError, match="not available"):
        speech.TTS(model, voice, "Explain")


@pytest.mark.parametrize("key", [None, "test-only"])
def test_speech_stream_and_client_selection(monkeypatch, key):
    client = MagicMock()
    monkeypatch.setattr(speech, "AsyncOpenAI", client)
    create = client.return_value.audio.speech.with_streaming_response.create
    response = create.return_value.__aenter__.return_value
    response.read = AsyncMock(return_value=b"audio")
    speaker = speech.TTS("gpt-4o-mini-tts", "alloy", "Speak slowly", api_key=key)
    assert asyncio.run(speaker.speak("Example")) == b"audio"
    client.assert_called_once_with(**({"api_key": key} if key else {}))
    create.assert_called_once_with(model="gpt-4o-mini-tts", voice="alloy", input="Example",
                                   instructions="Speak slowly", response_format="wav")
    create.return_value.__aexit__.assert_awaited_once()


def test_dialogue_keeps_times_and_continuations():
    lines = speech.split_lines("**Ada**: Meet at 10:30.\n\nBring notes.\nLee: Agreed.")
    assert [(speaker, text.strip()) for speaker, text in lines] == [
        ("Ada", "Meet at 10:30."), ("Ada", "Bring notes."), ("Lee", "Agreed.")]


def test_presentation_preserves_speaker_order(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    completion = MagicMock()
    completion.return_value.complete.return_value = "Narrator: Intro\nHistorian: Timeline\nNarrator: End"
    monkeypatch.setattr(speech, "Completions", completion)
    spoken = []

    async def speak(self, message):
        spoken.append((self.instructions, message.strip(), self.api_key))
        return message.strip().encode()

    monkeypatch.setattr(speech.TTS, "speak", speak)
    speech.construct_presentation_from_structured_notes({"topic": "Astronomy"}, api_key="test-only")
    assert "Astronomy" in completion.return_value.complete.call_args.args[0]
    assert [text for _, text, _ in spoken] == ["Intro", "Timeline", "End"]
    assert all(key == "test-only" for _, _, key in spoken)
    assert spoken[0][0] == spoken[2][0]
    assert (tmp_path / "presentation.wav").read_bytes() == b"IntroTimelineEnd"
