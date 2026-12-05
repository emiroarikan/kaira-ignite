import io
import wave

from voice import MockTTS, get_tts


def test_mock_returns_wav():
    wav = MockTTS().synth("hello")
    with wave.open(io.BytesIO(wav)) as w:
        assert w.getframerate() == 16000 and w.getnframes() > 0


def test_default_backend_is_mock(monkeypatch):
    monkeypatch.delenv("TTS_BACKEND", raising=False)
    assert isinstance(get_tts(), MockTTS)
