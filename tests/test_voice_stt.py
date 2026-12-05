import shutil
import subprocess
import time
import wave
from pathlib import Path

import numpy as np
import pytest

from voice.stt import MockSTT, WhisperSTT, clean, get_stt

SCRATCH = Path("/private/tmp/claude-501/-Users-emirhan-Desktop-Workspace-KAIRA-IGNITE/"
               "644f66a6-5368-4d4f-94ef-788978a2de35/scratchpad/stt")


def test_mock_and_factory(monkeypatch):
    assert MockSTT().transcribe(np.zeros(16000, np.float32)) == ""
    assert MockSTT("hello").transcribe(np.zeros(1, np.float32)) == "hello"
    monkeypatch.delenv("STT_BACKEND", raising=False)
    assert isinstance(get_stt(), MockSTT)
    assert isinstance(get_stt("whisper"), WhisperSTT)  # lazy: no model load, no faster-whisper needed
    with pytest.raises(ValueError):
        get_stt("nope")


@pytest.mark.parametrize("text", ["", " ", "Thank you.", "Thanks for watching!", "you", "...", "[BLANK_AUDIO]",
                                  "(music)", "Thank you for watching."])
def test_hallucinations_dropped(text):
    assert clean(text) == ""


def test_real_text_kept():
    assert clean("  Where is   my phone? ") == "Where is my phone?"
    assert clean("Thank you, Kaira") == "Thank you, Kaira"
    assert clean("Thank you.", expecting_reply=True) == "Thank you."   # right after an answer it is real
    assert clean("Thanks for watching!", expecting_reply=True) == ""
    assert clean("Okay.") == "Okay."


def test_whisper_on_synthesised_speech(tmp_path):
    pytest.importorskip("faster_whisper")
    if not shutil.which("say"):
        pytest.skip("needs macOS `say` to synthesise speech silently")
    wav = tmp_path / "phone.wav"
    subprocess.run(["say", "-o", str(wav), "--file-format=WAVE", "--data-format=LEI16@16000",
                    "Kaira, where is my phone"], check=True)
    with wave.open(str(wav)) as w:
        pcm = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768.0
    stt = WhisperSTT()
    if not (stt.model_dir / "models--Systran--faster-whisper-tiny.en").exists() and \
            not list(stt.model_dir.glob(f"*{stt.model_name}*")):
        pytest.skip("whisper model not downloaded: bash scripts/download_whisper.sh")
    t = time.time()
    text = stt.transcribe(pcm)
    print(f"whisper {stt.model_name}: {text!r} in {time.time() - t:.2f} s (incl. model load)")
    assert "phone" in text.lower()
    assert stt.transcribe(np.zeros(16000, np.float32)) == ""


def test_whisper_uses_its_voice_detector_unless_turned_off(monkeypatch):
    import numpy as np

    from voice.stt import WhisperSTT

    class Model:
        def transcribe(self, audio, **kw):
            self.kw = kw
            return [type("S", (), {"text": " where is my phone"})()], None

    for env, want in (("", True), ("0", False)):
        monkeypatch.setenv("STT_VAD", env or "1")
        stt = WhisperSTT()
        stt._model = Model()
        assert stt.transcribe(np.zeros(16000, np.float32)) == "where is my phone"
        assert stt._model.kw["vad_filter"] is want
