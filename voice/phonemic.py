"""The phone's microphone as the station's microphone (D-019): `MIC_BACKEND=phone`.

    phone browser (getUserMedia) --WebSocket, 16 kHz int16--> PhoneMic (a MicSource) --> Segmenter -> Whisper

The person opens `https://<station-ip>:8443/` on the phone, taps "Start microphone" once and leaves the page open
(screen on: the page asks for a wake lock). Later visits start by themselves (the browser remembers the
permission); pin the page to the home screen. Only the phone the earphone relay uses may send audio (`allow_from`). Everything after the socket is the normal `Listener` path, so the
mute while the station speaks, barge-in and the segmenter work unchanged.

Why HTTPS: a browser only gives a page the microphone on a secure origin, and a plain `http://192.168...` is
not one. The station makes a self-signed certificate once (needs `openssl`, kept in `models/phone_mic/`); the
phone shows a warning the first time: Advanced, then Proceed.

Wire format: binary frames of little-endian int16 mono; an optional first text frame `{"rate": 16000}` says
the sample rate (the page already sends 16 kHz, the station resamples anything else). One phone at a time:
a new connection replaces the old one.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import shutil
import socket
import ssl
import subprocess
import time
from pathlib import Path
from typing import Optional

import numpy as np
from aiohttp import WSMsgType, web

from .listen import BLOCK, RATE, MicSource

log = logging.getLogger(__name__)

DEFAULT_PORT = 8443
CERT_DIR = Path(__file__).resolve().parent.parent / "models" / "phone_mic"

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>KAIRA microphone</title>
<style>
body{margin:0;min-height:100vh;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:20px;
background:#14161c;color:#eef;font:18px system-ui,sans-serif;text-align:center;padding:16px;box-sizing:border-box}
button{font:inherit;font-size:22px;padding:18px 34px;border:0;border-radius:16px;background:#5b8cff;color:#fff}
button.on{background:#2a2f3a}
#bar{width:min(80vw,360px);height:14px;border-radius:7px;background:#2a2f3a;overflow:hidden}
#lvl{height:100%;width:0;background:#6fdc8c;transition:width .08s}
#st{min-height:3em;opacity:.85}
</style></head><body>
<h2>KAIRA hears through this phone</h2>
<button id="b">Start microphone</button>
<div id="bar"><div id="lvl"></div></div>
<div id="st">Keep this page open and the screen on.</div>
<script>
const OUT = 16000, SEND = 480; // station wants 16 kHz; send 30 ms frames
const st = document.getElementById('st'), btn = document.getElementById('b'), lvl = document.getElementById('lvl');
let ws = null, ctx = null, stream = null, wake = null, running = false, queue = [], acc = 0, accN = 0, pos = 0;
const say = t => st.textContent = t;

function connect() {
  if (!running) return;
  ws = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws');
  ws.binaryType = 'arraybuffer';
  ws.onopen = () => { ws.send(JSON.stringify({rate: OUT})); say('Connected: the station can hear you.'); };
  ws.onclose = () => { if (running) { say('Lost the station, reconnecting...'); setTimeout(connect, 1500); } };
}

function feed(input, sr) {          // input: Float32Array at sr -> box-average down to 16 kHz -> int16 frames
  const ratio = sr / OUT;
  let peak = 0;
  for (let i = 0; i < input.length; i++) {
    const v = input[i]; acc += v; accN++; peak = Math.max(peak, Math.abs(v)); pos++;
    if (pos >= ratio) {
      pos -= ratio;
      const s = Math.max(-1, Math.min(1, acc / accN)); acc = 0; accN = 0;
      queue.push(s < 0 ? s * 32768 : s * 32767);
      if (queue.length >= SEND) {
        const out = new Int16Array(queue.splice(0, SEND));
        if (ws && ws.readyState === 1 && ws.bufferedAmount < 200000) ws.send(out.buffer);
      }
    }
  }
  lvl.style.width = Math.min(100, peak * 300) + '%';
}

const WORKLET = `class P extends AudioWorkletProcessor{process(i){const c=i[0][0];if(c)this.port.postMessage(c.slice(0));return true}}
registerProcessor('p',P)`;

async function start() {
  stream = await navigator.mediaDevices.getUserMedia({audio: {channelCount: 1, echoCancellation: true,
                                                               noiseSuppression: true, autoGainControl: true}});
  ctx = new (window.AudioContext || window.webkitAudioContext)();
  const src = ctx.createMediaStreamSource(stream);
  const mute = ctx.createGain(); mute.gain.value = 0; mute.connect(ctx.destination);
  if (ctx.audioWorklet) {
    await ctx.audioWorklet.addModule(URL.createObjectURL(new Blob([WORKLET], {type: 'application/javascript'})));
    const node = new AudioWorkletNode(ctx, 'p');
    node.port.onmessage = e => feed(e.data, ctx.sampleRate);
    src.connect(node); node.connect(mute);
  } else {                           // old browsers
    const node = ctx.createScriptProcessor(2048, 1, 1);
    node.onaudioprocess = e => feed(e.inputBuffer.getChannelData(0), ctx.sampleRate);
    src.connect(node); node.connect(mute);
  }
  await ctx.resume();
}

async function keepAwake() {
  try { if (navigator.wakeLock) wake = await navigator.wakeLock.request('screen'); } catch (e) {}
}
document.addEventListener('visibilitychange', () => { if (running && document.visibilityState === 'visible') keepAwake(); });

async function go() {
  try {
    running = true; queue = []; acc = accN = pos = 0;
    await start(); await keepAwake(); connect();
    btn.textContent = 'Stop'; btn.classList.add('on'); say('Starting...');
    try { localStorage.setItem('kaira-mic', '1'); } catch (e) {}
  } catch (e) {
    running = false;
    say(window.isSecureContext ? 'Tap Start microphone to allow it. (' + e.message + ')' : 'This page must be opened with https:// to use the microphone.');
  }
}

btn.onclick = async () => {
  if (running) {
    running = false; if (ws) ws.close(); if (stream) stream.getTracks().forEach(t => t.stop());
    if (ctx) ctx.close(); if (wake) wake.release().catch(() => {});
    btn.textContent = 'Start microphone'; btn.classList.remove('on'); lvl.style.width = '0'; say('Stopped.');
    try { localStorage.removeItem('kaira-mic'); } catch (e) {}
    return;
  }
  go();
};

// After the first tap the page starts by itself every time it is opened (or reloaded after a drop).
(async () => {
  let was = false;
  try { was = localStorage.getItem('kaira-mic') === '1'; } catch (e) {}
  let granted = false;
  try { granted = (await navigator.permissions.query({name: 'microphone'})).state === 'granted'; } catch (e) {}
  if (was || granted) go();
})();
</script></body></html>"""


def local_ips() -> list[str]:
    """This machine's usable IPv4 addresses (the one with a route out first)."""
    ips: list[str] = []
    with contextlib.suppress(Exception):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))  # no packet is sent: this only picks the interface
        ips.append(s.getsockname()[0])
        s.close()
    with contextlib.suppress(Exception):
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in ips and not ip.startswith("127."):
                ips.append(ip)
    return ips


def ensure_cert(directory: Path = CERT_DIR) -> tuple[Path, Path]:
    """A self-signed certificate and key, made once with openssl and reused (the phone remembers its exception)."""
    cert, key = directory / "cert.pem", directory / "key.pem"
    if cert.exists() and key.exists():
        return cert, key
    if not shutil.which("openssl"):
        raise RuntimeError("the phone microphone needs openssl to make its certificate: sudo apt install openssl")
    directory.mkdir(parents=True, exist_ok=True)
    san = ",".join(["DNS:localhost", "IP:127.0.0.1"] + [f"IP:{ip}" for ip in local_ips()])
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "3650", "-subj", "/CN=kaira",
                    "-addext", f"subjectAltName={san}", "-keyout", str(key), "-out", str(cert)],
                   check=True, capture_output=True)
    os.chmod(key, 0o600)
    log.info("phone microphone: made a self-signed certificate in %s", directory)
    return cert, key


def resample(pcm: np.ndarray, rate: int) -> np.ndarray:
    """float32 mono at `rate` -> RATE (linear; plenty for speech)."""
    if rate == RATE or pcm.size == 0:
        return pcm
    n = max(1, round(pcm.size * RATE / rate))
    return np.interp(np.linspace(0, pcm.size - 1, n), np.arange(pcm.size), pcm).astype(np.float32)


class PhoneMic(MicSource):
    name = "phone"

    def __init__(self, port: Optional[int] = None, tls: bool = True, cert_dir: Path = CERT_DIR,
                 allow_from: Optional[list[str]] = None) -> None:
        super().__init__()
        # Only these IPs may send audio (the phone the earphone relay already talks to). Empty: any device.
        # This machine itself is always allowed (tests, a laptop browser).
        self.allow_from = {ip for ip in (allow_from or []) if ip}
        self.port = DEFAULT_PORT if port is None else port
        self.tls, self.cert_dir = tls, cert_dir
        self.connected = False
        self.last_audio = 0.0   # wall clock of the last frame
        self._pending = np.zeros(0, np.float32)
        self._ws: Optional[web.WebSocketResponse] = None
        self._runner: Optional[web.AppRunner] = None

    # ------------------------------------------------------------------------------------ server
    @property
    def urls(self) -> list[str]:
        scheme = "https" if self.tls else "http"
        return [f"{scheme}://{ip}:{self.port}/" for ip in (local_ips() or ["<station-ip>"])]

    async def start(self) -> None:
        await super().start()
        app = web.Application()
        app.add_routes([web.get("/", self._page), web.get("/ws", self._socket)])
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        ctx = None
        if self.tls:
            cert, key = ensure_cert(self.cert_dir)
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(cert, key)
        site = web.TCPSite(self._runner, "0.0.0.0", self.port, ssl_context=ctx)
        await site.start()
        self.port = site._server.sockets[0].getsockname()[1]  # when asked for port 0
        log.info("microphone: the phone. Open %s on the phone, tap Start microphone", "  or  ".join(self.urls))

    async def stop(self) -> None:
        if self._ws is not None:
            with contextlib.suppress(Exception):
                await self._ws.close()
        if self._runner is not None:
            with contextlib.suppress(Exception):
                await self._runner.cleanup()
            self._runner = None

    def _allowed(self, request: web.Request) -> bool:
        ip = request.remote or ""
        ok = not self.allow_from or ip in self.allow_from or ip in ("127.0.0.1", "::1")
        if not ok:
            log.warning("phone microphone: refused %s (only %s may send audio)", ip, ", ".join(sorted(self.allow_from)))
        return ok

    async def _page(self, request: web.Request) -> web.Response:
        if not self._allowed(request):
            raise web.HTTPForbidden(text="This station only listens to its own phone.")
        return web.Response(text=PAGE, content_type="text/html", headers={"Cache-Control": "no-store"})

    async def _socket(self, request: web.Request) -> web.WebSocketResponse:
        if not self._allowed(request):
            raise web.HTTPForbidden(text="This station only listens to its own phone.")
        ws = web.WebSocketResponse(heartbeat=10, max_msg_size=1 << 20)
        await ws.prepare(request)
        if self._ws is not None and not self._ws.closed:
            await self._ws.close()  # the newest phone wins
        self._ws, self.connected, self._pending = ws, True, np.zeros(0, np.float32)
        rate = RATE
        log.info("phone microphone connected from %s", request.remote)
        try:
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    with contextlib.suppress(ValueError, TypeError, KeyError):
                        r = int(json.loads(msg.data)["rate"])
                        if 8000 <= r <= 96000:
                            rate = r
                elif msg.type == WSMsgType.BINARY:
                    self.feed_pcm16(msg.data, rate)
        finally:
            if self._ws is ws:
                self.connected = False
                log.warning("phone microphone disconnected: the station cannot hear until the page reconnects")
        return ws

    # --------------------------------------------------------------------------------- audio in
    def feed_pcm16(self, data: bytes, rate: int = RATE) -> None:
        """Little-endian int16 mono at `rate` -> 30 ms float32 blocks on the queue."""
        data = data[: len(data) // 2 * 2]
        if not data:
            return
        self.last_audio = time.time()
        pcm = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0
        buf = np.concatenate([self._pending, resample(pcm, rate)])
        n = len(buf) // BLOCK * BLOCK
        for i in range(0, n, BLOCK):
            self._push(buf[i:i + BLOCK].copy())
        self._pending = buf[n:]
