import io
import json
import urllib.error
import wave
from types import SimpleNamespace

import pytest

from voice import cloud
from voice.cloud import CachedFallbackTTS, ElevenLabsTTS


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeHTTP:
    """Stands in for http.client.HTTPSConnection; `script` says what each request does."""
    made, requests = [], []

    def __init__(self, host, timeout=None, context=None):
        self.host, self.timeout = host, timeout
        FakeHTTP.made.append(self)

    def request(self, method, path, body=None, headers=None):
        FakeHTTP.requests.append(dict(path=path, key=headers["xi-api-key"], body=json.loads(body), conn=self))
        step = FakeHTTP.script.pop(0)
        if isinstance(step, Exception):
            raise step
        self._status = step

    def getresponse(self):
        status = self._status
        return SimpleNamespace(status=status, read=lambda: b"\x01\x00" * 22050 if status == 200 else b'{"detail":"bad key"}')

    def close(self):
        pass


@pytest.fixture
def fake_http(monkeypatch):
    FakeHTTP.made, FakeHTTP.requests, FakeHTTP.script = [], [], []
    monkeypatch.setattr(cloud.http.client, "HTTPSConnection", FakeHTTP)
    return FakeHTTP


def test_elevenlabs_request_and_wav(fake_http):
    fake_http.script = [200, 200]
    tts = ElevenLabsTTS(api_key="k", voice_id="v1")
    wav = tts.synth("Hello")
    with wave.open(io.BytesIO(wav)) as w:
        assert (w.getframerate(), w.getnframes()) == (22050, 22050)
    r = fake_http.requests[0]
    assert fake_http.made[0].host == "api.elevenlabs.io"
    assert r["path"].startswith("/v1/text-to-speech/v1?output_format=pcm_22050")
    assert r["key"] == "k" and r["body"]["text"] == "Hello"
    tts.synth("Again")
    assert len(fake_http.made) == 1  # the second sentence reuses the open connection (slow Wi-Fi: 1-3 s saved)


def test_a_stale_connection_is_retried_once_but_a_dead_network_is_not(fake_http):
    tts = ElevenLabsTTS(api_key="k")
    fake_http.script = [200, ConnectionResetError("idle timeout"), 200]
    tts.synth("one")
    tts.synth("two")  # the kept connection was closed by the server: retried on a new one
    assert len(fake_http.made) == 2
    fake_http.script = [ConnectionResetError("gone"), OSError("no route")]
    with pytest.raises(RuntimeError):
        tts.synth("three")  # stale, then the new connection fails too: give up, the fallback speaks
    assert len(fake_http.made) == 3


def test_http_error_is_reported(fake_http):
    fake_http.script = [401]
    with pytest.raises(RuntimeError, match="401"):
        ElevenLabsTTS(api_key="bad").synth("Hello")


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


def test_a_write_that_dies_halfway_is_not_cached(tmp_path, monkeypatch):
    real = cloud.Path.write_bytes

    def half(self, data):
        real(self, data[: len(data) // 2])
        raise OSError("disk full")

    monkeypatch.setattr(cloud.Path, "write_bytes", half)
    tts = CachedFallbackTTS(Primary(), Local(), cache_dir=tmp_path)
    assert tts.synth("one") == b"LOCAL:one"
    assert not tts.cached("one")  # a half-written wav must not be served as the voice next time


def test_tls_context_is_built_once():
    from voice.cloud import tls_context

    assert tls_context() is tls_context()
