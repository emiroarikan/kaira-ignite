import io
import json
import urllib.error
import wave

import pytest

from voice import cloud
from voice.cloud import CachedFallbackTTS, ElevenLabsTTS


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_elevenlabs_request_and_wav(monkeypatch):
    seen = {}

    def fake_urlopen(req, timeout):
        seen.update(url=req.full_url, key=req.headers["Xi-api-key"], body=json.loads(req.data), timeout=timeout)
        return FakeResponse(b"\x01\x00" * 22050)  # 1 s of PCM

    monkeypatch.setattr(cloud.urllib.request, "urlopen", fake_urlopen)
    wav = ElevenLabsTTS(api_key="k", voice_id="v1").synth("Hello")
    with wave.open(io.BytesIO(wav)) as w:
        assert (w.getframerate(), w.getnframes()) == (22050, 22050)
    assert seen["url"].startswith("https://api.elevenlabs.io/v1/text-to-speech/v1?output_format=pcm_22050")
    assert seen["key"] == "k" and seen["body"]["text"] == "Hello"


def test_missing_key_is_a_clear_error(monkeypatch):
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    with pytest.raises(ValueError, match="ELEVENLABS_API_KEY"):
        ElevenLabsTTS()


class Primary:
    voice_id, model = "v", "m"

    def __init__(self, fail=False):
        self.fail, self.calls = fail, 0

    def synth(self, text):
        self.calls += 1
        if self.fail:
            raise urllib.error.URLError("no network")
        return b"CLOUD:" + text.encode()


class Local:
    def synth(self, text):
        return b"LOCAL:" + text.encode()


def test_cache_makes_a_sentence_work_offline(tmp_path):
    up = Primary()
    tts = CachedFallbackTTS(up, Local(), cache_dir=tmp_path)
    assert tts.synth("Are you alright?") == b"CLOUD:Are you alright?"
    down = Primary(fail=True)
    offline = CachedFallbackTTS(down, Local(), cache_dir=tmp_path)
    assert offline.synth("Are you alright?") == b"CLOUD:Are you alright?" and down.calls == 0


def test_falls_back_and_does_not_wait_for_the_cloud_again_soon(tmp_path):
    down = Primary(fail=True)
    tts = CachedFallbackTTS(down, Local(), cache_dir=tmp_path, retry_after_s=30)
    assert tts.synth("one") == b"LOCAL:one"
    assert tts.synth("two") == b"LOCAL:two" and down.calls == 1  # second sentence did not try the cloud
