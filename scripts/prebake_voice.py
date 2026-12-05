"""Render the fixed sentences (voice/phrases.py) and the reminders once with the cloud voice, into the offline cache.

    python scripts/prebake_voice.py            # needs ELEVENLABS_API_KEY in .env and internet, once
Run it before the demo (and again after changing the voice or the sentences). Plays nothing.
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
try:
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
except ImportError:
    pass

from voice.cloud import CachedFallbackTTS, ElevenLabsTTS  # noqa: E402
from voice.phrases import FIXED, personal  # noqa: E402
from voice.tts import MockTTS  # noqa: E402


def reminder_texts() -> list[str]:
    """Each reminder as it is said on time ("It's nine o'clock. Time for ..."), plus the bare text."""
    from hub.reminders import parse

    path = ROOT / os.environ.get("REMINDERS_FILE", "config/reminders.json")
    try:
        items = json.loads(path.read_text())
    except (OSError, ValueError):
        return []
    out: list[str] = []
    for item in items:
        try:
            r = parse(item)
        except (KeyError, TypeError, ValueError):
            continue
        out += [t for t in dict.fromkeys((r.spoken(), r.text)) if t not in out]
    return out


def main() -> None:
    tts = CachedFallbackTTS(ElevenLabsTTS(), fallback=MockTTS(), retry_after_s=0)
    texts = FIXED + personal(os.environ.get("PERSON_NAME", "").strip()) + reminder_texts()
    done = 0
    for t in texts:
        if tts.cached(t):
            done += 1
            continue
        try:
            tts.synth(t)  # stores it in the cache when the cloud voice answers
            ok = tts.cached(t)
            done += ok
            print(("ok   " if ok else "FAIL ") + t + ("" if ok else "  (fell back, check key and network)"))
        except Exception as e:  # noqa: BLE001
            print(f"FAIL {t}: {e}")
    print(f"\n{done} of {len(texts)} sentences in the offline cache ({tts.cache_dir})")


if __name__ == "__main__":
    main()
