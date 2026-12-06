"""Pre-flight check before connecting the real parts: python -m hub.doctor [--phone URL] [--deep]

Prints one line per part (ok / warn / FAIL) with a hint how to fix it. Plays no sound and changes nothing.
Works on the Mac and on the Jetson. --deep also boots the OAK camera once (takes a few seconds) and times
one sentence of speech synthesis and one of transcription.
"""
from __future__ import annotations

import argparse
import asyncio
import importlib
import os
import platform
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Luxonis' own udev rule (needs sudo: agree first, AGENTS.md rule 12); also in docs/RUNBOOK.md and scripts/setup_jetson.sh.
UDEV_FIX = ("echo 'SUBSYSTEM==\"usb\", ATTRS{idVendor}==\"03e7\", MODE=\"0666\"' | sudo tee /etc/udev/rules.d/80-movidius.rules"
            " && sudo udevadm control --reload-rules && sudo udevadm trigger")
RESULTS: list[tuple[str, str, str]] = []


def report(status: str, part: str, detail: str) -> None:
    RESULTS.append((status, part, detail))
    mark = {"ok": "  ok ", "warn": " warn", "FAIL": " FAIL"}[status]
    print(f"[{mark}] {part:<16} {detail}")


def is_jetson() -> bool:
    return Path("/etc/nv_tegra_release").exists()


def check_python() -> None:
    v = sys.version_info
    report("ok" if v >= (3, 10) else "FAIL", "python", f"{platform.python_version()} at {sys.executable}")
    for mod, why in (("aiohttp", "screen server"), ("numpy", "earable pipeline"), ("scipy", "earable pipeline"),
                     ("open_wearables", "phone relay (earable)"), ("depthai", "OAK camera"),
                     ("cv2", "camera debug view")):
        try:
            importlib.import_module(mod)
            report("ok", mod, why)
        except Exception as e:  # noqa: BLE001 - any import failure means the same thing here
            report("FAIL", mod, f"{why}: {e.__class__.__name__}. Fix: pip install -r requirements.txt")


def check_oak(deep: bool) -> None:
    try:
        import depthai as dai
    except Exception:  # noqa: BLE001
        return
    devs = dai.Device.getAllAvailableDevices()
    if not devs:
        hint = "plug it in (USB 3 port and the short original cable)"
        if is_jetson() and not Path("/etc/udev/rules.d/80-movidius.rules").exists():
            hint += "; the udev rule is missing, run: " + UDEV_FIX
        report("FAIL", "OAK camera", f"not found: {hint}")
        return
    report("ok", "OAK camera", f"{len(devs)} found ({devs[0].deviceId})")
    if deep:
        try:
            t = time.time()
            with dai.Device() as d:
                speed = d.getUsbSpeed().name
                cams = len(d.getConnectedCameras())
                name = d.getDeviceName() if hasattr(d, "getDeviceName") else "OAK"  # not after the device is closed
            status = "ok" if speed in ("SUPER", "SUPER_PLUS") else "warn"
            report(status, "OAK boot", f"{name}, USB {speed}, "
                   f"{cams} cameras, {time.time() - t:.1f} s" + ("" if status == "ok" else " (USB 2: use a USB 3 cable/port)"))
        except Exception as e:  # noqa: BLE001
            report("FAIL", "OAK boot", f"{e}. Unplug and replug, then run again")


async def _ws_try(url: str) -> str | None:
    import aiohttp

    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=4)) as s:
            async with s.ws_connect(url):
                return None
    except Exception as e:  # noqa: BLE001
        return f"{e.__class__.__name__}: {e}"


def check_phone(url: str | None) -> None:
    if not url or "<" in url:
        report("warn", "phone relay", "no URL: pass --phone ws://<phone-ip>:8765/ws or set EARABLE_WS_URL in .env")
        return
    err = asyncio.run(_ws_try(url))
    if err is None:
        report("ok", "phone relay", f"{url} answers")
    else:
        report("FAIL", "phone relay", f"{url}: {err}. Same network as the phone? App open, connector on?")


def check_voice(deep: bool) -> None:
    backend = os.environ.get("TTS_BACKEND", "mock")
    voice = os.environ.get("PIPER_VOICE", "en_US-lessac-medium")
    model = ROOT / "models" / "piper" / f"{voice}.onnx"
    if backend == "piper":
        if not model.exists():
            report("FAIL", "voice", f"piper model missing: bash scripts/download_piper_voice.sh {voice}")
            return
        try:
            importlib.import_module("piper")
        except Exception:  # noqa: BLE001
            report("FAIL", "voice", "piper selected but not installed: pip install piper-tts")
            return
    report("ok" if backend != "mock" else "warn", "voice", f"TTS_BACKEND={backend}" +
           ("  (mock: speech only in the log)" if backend == "mock" else ""))
    if deep and backend != "mock":
        try:
            sys.path.insert(0, str(ROOT))
            from voice import get_tts

            t = time.time()
            wav = get_tts().synth("Hello, it's lovely to see you.")
            report("ok", "voice synth", f"{len(wav) // 1024} kB in {time.time() - t:.1f} s")
        except Exception as e:  # noqa: BLE001
            report("FAIL", "voice synth", str(e))


def check_cloud() -> None:
    """ElevenLabs key and offline cache, n8n alert webhook. Sends nothing (python -m hub.notify --test does)."""
    key = os.environ.get("ELEVENLABS_API_KEY", "")
    cache = ROOT / "models" / "tts_cache"
    cached = len(list(cache.glob("*.wav"))) if cache.exists() else 0
    if os.environ.get("TTS_BACKEND", "") == "elevenlabs" or key:
        report("ok" if key else "FAIL", "cloud voice",
               (f"ElevenLabs key set, {cached} sentences cached offline" if key else "TTS_BACKEND=elevenlabs but no "
                "ELEVENLABS_API_KEY in .env") + ("" if cached or not key else "; run python scripts/prebake_voice.py"))
    url = os.environ.get("N8N_WEBHOOK_URL", "")
    if url and "<" not in url:
        report("ok", "family alert", f"n8n webhook set ({url.split('/webhook')[0]}...); test: python -m hub.notify --test")
    else:
        report("warn", "family alert", "no N8N_WEBHOOK_URL: calls stay simulated (docs/alerts-and-cloud-voice.md)")


def check_audio() -> None:
    players = [p for p in ("aplay", "paplay", "afplay") if shutil.which(p)]
    if not players:
        report("FAIL", "speaker", "no audio player (aplay/paplay/afplay) found")
        return
    detail = f"player: {players[0]}"
    if shutil.which("aplay"):
        out = subprocess.run(["aplay", "-l"], capture_output=True, text=True).stdout
        cards = [line.split(":")[1].strip() for line in out.splitlines() if line.startswith("card")]
        detail += f"; sound cards: {', '.join(cards) or 'none'}"
        if not cards:
            report("FAIL", "speaker", detail + ". Plug the USB audio adapter / speaker in")
            return
    report("ok", "speaker", detail + f" (not played; test: python -m voice 'Hello' -o /tmp/h.wav && {players[0]} /tmp/h.wav)")
    out = os.environ.get("AUDIO_OUTPUT", "speaker").lower()
    if out in ("earphone", "both"):
        url = os.environ.get("EARABLE_WS_URL", "")
        ok = bool(url) and "<" not in url and "PHONE-IP" not in url
        report("ok" if ok else "warn", "speech output",
               f"AUDIO_OUTPUT={out}: the phone app plays it; set the phone's media audio to the earphone (Bluetooth), "
               "else it comes out of the phone" + ("" if ok else ". Needs EARABLE_WS_URL or --phone"))
    elif out != "speaker":
        report("FAIL", "speech output", f"AUDIO_OUTPUT={out!r}: use speaker, earphone or both")


def check_microphone() -> None:
    sys.path.insert(0, str(ROOT))
    try:
        from voice.listen import _sd_input_devices, resolve_backend

        backend = resolve_backend()
    except Exception as e:  # noqa: BLE001
        report("FAIL", "microphone", f"{e}")
        return
    dev = os.environ.get("MIC_DEVICE") or "default"
    if backend == "sounddevice":
        try:
            names = _sd_input_devices()
        except Exception as e:  # noqa: BLE001
            report("FAIL", "microphone", f"sounddevice unusable ({e.__class__.__name__}). Fix: pip install sounddevice"
                   " (Jetson: sudo apt install libportaudio2) or set MIC_BACKEND=arecord")
            return
        report("ok" if names else "FAIL", "microphone",
               f"sounddevice, device {dev}; inputs: {', '.join(names) or 'none, plug a microphone in'} (not recorded)")
    elif backend == "arecord":
        if not shutil.which("arecord"):
            report("FAIL", "microphone", "MIC_BACKEND=arecord but arecord is missing: sudo apt install alsa-utils")
            return
        out = subprocess.run(["arecord", "-l"], capture_output=True, text=True).stdout
        cards = [ln.split(":")[1].strip() for ln in out.splitlines() if ln.startswith("card")]
        report("ok" if cards else "FAIL", "microphone",
               f"arecord, device {dev}; capture cards: {', '.join(cards) or 'none, plug the USB microphone in'} (not recorded)")
    elif backend == "phone":
        from voice.phonemic import CERT_DIR, DEFAULT_PORT, local_ips

        port = os.environ.get("PHONE_MIC_PORT") or DEFAULT_PORT
        urls = " or ".join(f"https://{ip}:{port}/" for ip in local_ips()) or "https://<station-ip>:" + str(port) + "/"
        if (CERT_DIR / "cert.pem").exists() or shutil.which("openssl"):
            report("ok", "microphone", f"the phone's: open {urls} on the phone and tap Start microphone "
                   "(first time: Advanced, Proceed; same network as the station)")
        else:
            report("FAIL", "microphone", "MIC_BACKEND=phone needs openssl for its certificate: sudo apt install openssl")
    else:
        report("warn", "microphone", "none found (MIC_BACKEND=none or no input device): the station cannot hear")


def check_stt(deep: bool) -> None:
    backend = os.environ.get("STT_BACKEND", "mock").lower()
    if backend == "elevenlabs":
        from voice.scribe import ScribeSTT

        try:
            stt = ScribeSTT()
            if deep:
                start = time.monotonic()
                asyncio.run(stt.check())
                report(
                    "ok",
                    "speech to text",
                    f"Scribe {stt.model} session opened in {time.monotonic() - start:.2f} s",
                )
            else:
                report(
                    "ok",
                    "speech to text",
                    f"Scribe {stt.model} configured (use --deep to check the session)",
                )
        except Exception as exc:  # noqa: BLE001
            report("FAIL", "speech to text", f"{type(exc).__name__}: {exc}")
        return
    model = os.environ.get("STT_MODEL", "tiny.en")
    if backend != "whisper":
        report("warn" if backend == "mock" else "FAIL", "speech to text", f"STT_BACKEND={backend}" +
               ("  (mock: the station does not understand speech)" if backend == "mock" else " is not known"))
        return
    try:
        importlib.import_module("faster_whisper")
    except Exception:  # noqa: BLE001
        report("FAIL", "speech to text", "whisper selected but faster-whisper missing: pip install -r requirements-voice.txt")
        return
    cached = list((ROOT / "models" / "whisper").glob(f"*{model}*"))
    if not cached:
        report("FAIL", "speech to text", f"model {model} not downloaded: bash scripts/download_whisper.sh {model}")
        return
    report("ok", "speech to text", f"STT_BACKEND=whisper, model {model} present")
    if deep:
        try:
            import numpy as np

            from voice.stt import WhisperSTT

            stt = WhisperSTT()
            pcm, what = np.zeros(16000, np.float32), "1 s of silence"
            tmp = Path("/tmp/kaira_stt_doctor.wav")
            if shutil.which("say"):  # macOS: synthesise to a file, plays nothing
                subprocess.run(["say", "-o", str(tmp), "--file-format=WAVE", "--data-format=LEI16@16000",
                                "Jonathan, where is my phone"], check=True, capture_output=True)
                import wave

                with wave.open(str(tmp)) as w:
                    pcm = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768.0
                what = "'Jonathan, where is my phone'"
            stt.transcribe(pcm)  # loads the model
            t = time.time()
            text = stt.transcribe(pcm)
            report("ok", "stt timing", f"{what} -> {text!r} in {time.time() - t:.2f} s (model already loaded)")
        except Exception as e:  # noqa: BLE001
            report("FAIL", "stt timing", str(e))


def check_screen(port: int) -> None:
    with socket.socket() as s:
        busy = s.connect_ex(("127.0.0.1", port)) == 0
    report("warn" if busy else "ok", "screen port", f"{port} {'is already in use (another hub running?)' if busy else 'is free'}")
    browsers = [b for b in ("chromium-browser", "chromium", "google-chrome") if shutil.which(b)]
    if sys.platform == "darwin" and Path("/Applications/Google Chrome.app").exists():
        browsers.append("Google Chrome.app")
    report("ok" if browsers else "warn", "browser", browsers[0] if browsers else "no Chromium found for kiosk mode")


def check_network() -> None:
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except socket.gaierror:
        pass
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))
            ips.add(s.getsockname()[0])
        except OSError:
            pass
    ips.discard("127.0.0.1")
    report("ok" if ips else "warn", "network", f"this machine: {', '.join(sorted(ips)) or 'no network'}")


def check_jetson() -> None:
    if not is_jetson():
        return
    rel = Path("/etc/nv_tegra_release").read_text().split(",")[0].strip()
    report("ok", "jetson", rel)
    report("ok" if shutil.which("tegrastats") else "warn", "tegrastats", "for RAM/CPU during the load test (T-17)")
    rule = Path("/etc/udev/rules.d/80-movidius.rules")
    report("ok" if rule.exists() else "FAIL", "OAK udev rule",
           "present" if rule.exists() else "missing (needs sudo, agree first: AGENTS.md rule 12): " + UDEV_FIX)


def check_llm(deep: bool) -> None:
    """The scoped language model (D-018). --deep sends one short chat request and times it (costs a fraction of a cent)."""
    backend = os.environ.get("LLM_BACKEND", "templates").lower()
    if backend in ("templates", "", "none"):
        report("ok", "words", "LLM_BACKEND=templates (fixed sentences, nothing sent)")
        return
    sys.path.insert(0, str(ROOT))
    try:
        from hub.llm import get_llm
        from hub.messages import LlmRequest

        llm = get_llm(backend)
    except Exception as e:  # noqa: BLE001
        report("FAIL", "words", f"LLM_BACKEND={backend}: {e} (the station falls back to the fixed sentences)")
        return
    report("ok", "words", f"LLM_BACKEND={backend} ({getattr(llm, 'model', type(llm).__name__)})")
    if deep:
        limit = float(os.environ.get("LLM_TIMEOUT_S", "1.5"))
        req = LlmRequest(ts=time.time(), ref=0, kind="chat", text="hello jonathan", fallback="", context="")
        try:
            if hasattr(llm, "warm_up"):
                llm.warm_up()
            t = time.time()
            text = llm.reply(req)
            dt = time.time() - t
            report("ok" if text and dt <= limit else "warn", "words reply",
                   f"{dt:.2f} s (limit {limit:.1f} s): {text!r}" if text else f"no usable reply in {dt:.2f} s")
        except Exception as e:  # noqa: BLE001
            report("FAIL", "words reply", str(e))


def main() -> None:
    p = argparse.ArgumentParser(prog="hub.doctor")
    p.add_argument("--phone", default=None, help="phone relay URL (default: EARABLE_WS_URL)")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--deep", action="store_true",
                   help="also boot the OAK once, time one speech synthesis and one language model reply")
    a = p.parse_args()
    try:
        from dotenv import load_dotenv

        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    print(f"KAIRA doctor on {platform.node()} ({'Jetson' if is_jetson() else platform.system()})\n")
    check_python()
    check_jetson()
    check_network()
    check_oak(a.deep)
    check_phone(a.phone or os.environ.get("EARABLE_WS_URL"))
    check_voice(a.deep)
    check_cloud()
    check_llm(a.deep)
    check_audio()
    check_microphone()
    check_stt(a.deep)
    check_screen(a.port)
    fails = sum(1 for s, _, _ in RESULTS if s == "FAIL")
    warns = sum(1 for s, _, _ in RESULTS if s == "warn")
    print(f"\n{fails} problem(s), {warns} warning(s).")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
