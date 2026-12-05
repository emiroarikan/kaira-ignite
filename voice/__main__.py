"""python -m voice "Hello" -o hello.wav   (uses TTS_BACKEND, default mock)"""
import argparse
import logging
from pathlib import Path

from voice import get_tts

try:  # read .env like the hub does (TTS_BACKEND, ELEVENLABS_API_KEY ...); real environment variables win
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=False)
except ImportError:
    pass

logging.basicConfig(level=logging.INFO)
p = argparse.ArgumentParser()
p.add_argument("text")
p.add_argument("-o", "--out", default="out.wav")
a = p.parse_args()
wav = get_tts().synth(a.text)
Path(a.out).parent.mkdir(parents=True, exist_ok=True)
with open(a.out, "wb") as f:
    f.write(wav)
print(f"wrote {a.out} ({len(wav)} bytes)")
