"""python -m voice "Hello" -o hello.wav   (uses TTS_BACKEND, default mock)"""
import argparse
import logging

from voice import get_tts

logging.basicConfig(level=logging.INFO)
p = argparse.ArgumentParser()
p.add_argument("text")
p.add_argument("-o", "--out", default="out.wav")
a = p.parse_args()
wav = get_tts().synth(a.text)
with open(a.out, "wb") as f:
    f.write(wav)
print(f"wrote {a.out} ({len(wav)} bytes)")
