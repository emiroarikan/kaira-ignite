#!/usr/bin/env python
"""Which speech-to-text model understands OUR sentences, and how fast? (T-38)

Runs the production path (voice.stt.WhisperSTT: same prompt, VAD and clean-up) over a fixed list of sentences with
several faster-whisper models, then parses the text with the rules (hub/intent.py) and with the fuzzy router, and prints
one table: word accuracy, intents understood, seconds per sentence.

    python scripts/bench_stt.py --say                      # Mac: the sentences are spoken by macOS `say` (a smoke test)
    python scripts/bench_stt.py --say --noise 0.03         # the same with room noise added
    python scripts/bench_stt.py --record                   # you read each sentence into the microphone (best data)
    python scripts/bench_stt.py --wav-dir data/bench       # 01.wav, 02.wav ... in the order of PHRASES (also from --record)
    python scripts/bench_stt.py --models tiny.en,base.en,small.en,distil-small.en

With STT_DEVICE=cuda in the environment the models run on the GPU if CTranslate2 has CUDA (docs/gpu-speech.md).
Run it ON THE JETSON with --wav-dir to get the numbers that matter (the Mac's CPU is much faster). Models are cached
in models/whisper/ (gitignored); the first run of each downloads it (internet).
"""
from __future__ import annotations

import argparse
import difflib
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hub.intent import normalise, parse  # noqa: E402
from hub.intent_router import FuzzyRouter, Refiner  # noqa: E402

# (what the person says, the intent the rules should find, the target for "find")
PHRASES = [
    ("Jonathan", "wake", None),
    ("Jonathan, how am I?", "check_in", None),
    ("Jonathan, how is my heart?", "check_in", None),
    ("Jonathan, what's around me?", "describe", None),
    ("Jonathan, what can you see?", "describe", None),
    ("Jonathan, where is my phone?", "find", "phone"),
    ("Jonathan, where are my glasses?", "find", "glasses"),
    ("Jonathan, I can't find my keys", "find", "keys"),
    ("Jonathan, have you seen my cup?", "find", "cup"),
    ("Where is the remote?", "find", "remote"),
    ("Jonathan, let's breathe", "relax", None),
    ("I feel stressed", "relax", None),
    ("Help!", "help", None),
    ("Help me", "help", None),
    ("I fell", "help", None),
    ("Call for help", "call", None),
    ("I'm okay", "im_ok", None),
    ("Yes please", "yes", None),
    ("No", "no", None),
    ("Thank you", "thanks", None),
    ("Stop", "stop", None),
]
RATE = 16000


def words(t: str) -> list[str]:
    return normalise(t).split()


def word_accuracy(ref: str, hyp: str) -> float:
    """1 - (word edit distance / reference words), clipped at 0."""
    a, b = words(ref), words(hyp)
    if not a:
        return 1.0 if not b else 0.0
    sm = difflib.SequenceMatcher(None, a, b)
    same = sum(m.size for m in sm.get_matching_blocks())
    return max(0.0, 1 - (max(len(a), len(b)) - same) / len(a))


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        assert w.getframerate() == RATE and w.getnchannels() == 1 and w.getsampwidth() == 2, f"{path}: need 16 kHz mono 16-bit"
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0


def synth_say(text: str, voice: str | None) -> np.ndarray:
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "s.wav"
        cmd = ["say", "-o", str(out), "--data-format=LEI16@16000"] + (["-v", voice] if voice else []) + [text]
        subprocess.run(cmd, check=True, capture_output=True)
        return read_wav(out)


def record(text: str, seconds: float) -> np.ndarray:
    import sounddevice as sd

    input(f'\nPress Enter, then say: "{text}"  ')
    audio = sd.rec(int(seconds * RATE), samplerate=RATE, channels=1, dtype="float32")
    sd.wait()
    return audio[:, 0]


def load_audio(args) -> list[np.ndarray]:
    if args.wav_dir:
        files = sorted(Path(args.wav_dir).glob("*.wav"))
        if len(files) < len(PHRASES):
            sys.exit(f"{args.wav_dir}: {len(files)} wav files, need {len(PHRASES)} (one per sentence, in order)")
        return [read_wav(f) for f in files[: len(PHRASES)]]
    if args.record:
        clips = [record(p[0], args.seconds) for p in PHRASES]
        if args.save:
            Path(args.save).mkdir(parents=True, exist_ok=True)
            for i, c in enumerate(clips, 1):
                with wave.open(str(Path(args.save) / f"{i:02d}.wav"), "wb") as w:
                    w.setnchannels(1), w.setsampwidth(2), w.setframerate(RATE)
                    w.writeframes((np.clip(c, -1, 1) * 32767).astype(np.int16).tobytes())
            print(f"saved {len(clips)} clips to {args.save} (use --wav-dir {args.save} on the Jetson)")
        return clips
    if args.say:
        return [synth_say(p[0], args.voice) for p in PHRASES]
    sys.exit("choose a sound source: --say, --record or --wav-dir")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--models", default="tiny.en,base.en,small.en", help="faster-whisper model names, comma separated")
    ap.add_argument("--say", action="store_true"), ap.add_argument("--voice", default=None)
    ap.add_argument("--record", action="store_true"), ap.add_argument("--seconds", type=float, default=3.0)
    ap.add_argument("--save", default=None, help="with --record: keep the clips in this folder")
    ap.add_argument("--wav-dir", default=None)
    ap.add_argument("--noise", type=float, default=0.0, help="add white noise of this level (0.02 is a quiet room)")
    ap.add_argument("--show", action="store_true", help="print every sentence as it was heard")
    args = ap.parse_args()

    from voice.stt import WhisperSTT

    clips = load_audio(args)
    rng = np.random.default_rng(1)
    if args.noise:
        clips = [np.clip(c + rng.normal(0, args.noise, c.shape).astype(np.float32), -1, 1) for c in clips]
    fuzzy = Refiner(FuzzyRouter())
    rows = []
    for name in [m.strip() for m in args.models.split(",") if m.strip()]:
        stt = WhisperSTT(model=name)
        t0 = time.perf_counter()
        try:
            stt._load()
        except Exception as e:  # noqa: BLE001
            print(f"{name}: cannot load ({type(e).__name__}: {e})")
            continue
        load_s = time.perf_counter() - t0
        stt.transcribe(clips[0])  # warm up: the first call is slower
        acc, ok_rules, ok_fuzzy, secs, heard_all = [], 0, 0, [], []
        for (text, kind, target), pcm in zip(PHRASES, clips):
            t0 = time.perf_counter()
            heard = stt.transcribe(pcm)
            secs.append(time.perf_counter() - t0)
            acc.append(word_accuracy(text, heard))
            i = parse(heard)
            ok_rules += i.kind == kind and (target is None or i.target == target)
            j = parse(fuzzy.refine(heard))
            ok_fuzzy += j.kind == kind and (target is None or j.target == target)
            heard_all.append((text, heard, i.kind))
            if args.show:
                print(f"  [{name}] {text!r:34} -> {heard!r:36} {i.kind}")
        n = len(PHRASES)
        rows.append((name, np.mean(acc) * 100, ok_rules / n * 100, ok_fuzzy / n * 100, np.mean(secs), max(secs), load_s))
    print(f"\n{len(PHRASES)} sentences, noise {args.noise}, source {'wav' if args.wav_dir else 'record' if args.record else 'say'}")
    print(f"{'model':18}{'words ok':>10}{'intent (rules)':>16}{'intent (+fuzzy)':>17}{'avg s':>8}{'worst s':>9}{'load s':>8}")
    for r in rows:
        print(f"{r[0]:18}{r[1]:9.0f}%{r[2]:15.0f}%{r[3]:16.0f}%{r[4]:8.2f}{r[5]:9.2f}{r[6]:8.1f}")


if __name__ == "__main__":
    main()
