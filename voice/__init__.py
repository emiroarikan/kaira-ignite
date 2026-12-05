"""Text to speech behind one interface (docs/INTERFACES.md, DECISIONS.md D-007)."""
from voice.tts import TTS, MockTTS, PiperTTS, get_tts

__all__ = ["TTS", "MockTTS", "PiperTTS", "get_tts"]
