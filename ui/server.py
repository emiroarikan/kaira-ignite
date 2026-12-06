"""Serves the touchscreen page and bridges it to the hub.

hub -> ui: call ``push_state()`` with the fields of ``UiState`` (docs/INTERFACES.md).
ui -> hub: ``on_action`` is called with ``{"ts": float, "action": str}`` (``UiAction``, one of ``ACTIONS``);
"find" also carries ``"target"``, the label to look for (at most 40 characters).
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path
from typing import Awaitable, Callable, Optional

from aiohttp import WSMsgType, web

log = logging.getLogger(__name__)

STATIC = Path(__file__).parent / "static"
MODES = ("ok", "stress", "breathing", "fall_alert", "calling", "guiding", "describe", "find")
FALL_COUNTDOWN_S = 20  # debug/mock only; in the real system the hub owns this timer
ACTIONS = ("im_ok", "call", "check_in", "relax", "describe", "find", "touch")
MAX_TARGET = 40

ActionHandler = Callable[[dict], Awaitable[None]]
DebugHandler = Callable[[str], Awaitable[None]]
CameraSource = Callable[[], Optional[bytes]]  # latest JPEG with the detections drawn on, or None

CAMERA_PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>KAIRA camera</title>
<style>body{margin:0;background:#111;color:#ddd;font:16px system-ui;display:flex;flex-direction:column;height:100vh}
p{margin:8px 12px}div{flex:1;min-height:0;display:flex;gap:8px}img{flex:1;min-width:0;object-fit:contain}</style></head>
<body><p>What the companion sees: green is the person the eyes follow%s</p><div><img src="/camera.mjpg">%s</div></body></html>"""


class UiServer:
    def __init__(self, on_action: Optional[ActionHandler] = None, debug: bool = False,
                 on_debug: Optional[DebugHandler] = None, camera: Optional[CameraSource] = None,
                 on_say: Optional[DebugHandler] = None, camera_depth: Optional[CameraSource] = None) -> None:
        self.on_action = on_action
        self.on_say = on_say  # typed text treated as if it was spoken (demo backup for a loud hall)
        self.on_debug = on_debug  # mock runs: the hub turns a debug key into a fake event
        self.camera = camera      # /camera shows it (debug view of the person detector)
        self.camera_depth = camera_depth  # optional second picture on /camera: the stereo depth, coloured
        self.camera_viewers = 0   # open /camera streams; the camera only draws its preview while > 0
        self.debug = debug  # debug keys 1-0 (mock runs only, see index.html)
        self.state: dict = {"ts": time.time(), "mode": "ok", "message": MESSAGES["ok"], "hr_bpm": None,
                            "countdown_s": None, "expression": None, "gaze_x": None, "scene": None,
                            "pointer": None}
        self._clients: set[web.WebSocketResponse] = set()
        self.app = web.Application()
        self.app.add_routes([
            web.get("/", self._index),
            web.get("/ws", self._ws),
            web.get("/camera", self._camera_page),
            web.get("/camera.mjpg", self._camera_stream),
            web.get("/camera_depth.mjpg", self._depth_stream),
            web.static("/static", STATIC),
        ])

    async def _index(self, request: web.Request) -> web.FileResponse:
        return web.FileResponse(STATIC / "index.html")

    async def _camera_page(self, request: web.Request) -> web.Response:
        if not self.camera:
            return web.Response(text="No camera: start the hub with --oak", status=404)
        depth = ("; right: depth, red near, blue far, black no reading", '<img src="/camera_depth.mjpg">')
        return web.Response(text=CAMERA_PAGE % (depth if self.camera_depth else ("", "")), content_type="text/html")

    async def _camera_stream(self, request: web.Request) -> web.StreamResponse:
        if not self.camera:
            raise web.HTTPNotFound()
        return await self._mjpeg(request, self.camera)

    async def _depth_stream(self, request: web.Request) -> web.StreamResponse:
        if not self.camera_depth:
            raise web.HTTPNotFound()
        return await self._mjpeg(request, self.camera_depth)

    async def _mjpeg(self, request: web.Request, source: CameraSource) -> web.StreamResponse:
        resp = web.StreamResponse(headers={"Content-Type": "multipart/x-mixed-replace; boundary=frame",
                                           "Cache-Control": "no-cache"})
        await resp.prepare(request)
        last = None
        self.camera_viewers += 1
        try:
            while True:
                jpg = source()
                if jpg is not None and jpg is not last:
                    last = jpg
                    await resp.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                                     + str(len(jpg)).encode() + b"\r\n\r\n" + jpg + b"\r\n")
                await asyncio.sleep(0.04)
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            self.camera_viewers -= 1
        return resp

    async def push_state(
        self, mode: str, message: str, hr_bpm: Optional[float] = None, countdown_s: Optional[int] = None,
        expression: Optional[str] = None, gaze_x: Optional[float] = None, scene: Optional[list] = None,
        pointer: Optional[dict] = None,
    ) -> None:
        if mode not in MODES:
            raise ValueError(f"unknown mode {mode!r}")
        self.state = {"ts": time.time(), "mode": mode, "message": message, "hr_bpm": hr_bpm,
                      "countdown_s": countdown_s, "expression": expression, "gaze_x": gaze_x,
                      "scene": scene, "pointer": pointer}
        await self._broadcast()

    async def push_speech(self, text: str, urgent: bool = False) -> None:
        """Tell the screen what is being spoken: the mouth talks and the sentence shows as a caption."""
        await self._send(json.dumps({"type": "speak", "text": text, "urgent": urgent}))

    async def push_heard(self, text: str) -> None:
        """What the microphone understood: the screen shows it in a small bubble ("You: where is my phone")."""
        await self._send(json.dumps({"type": "heard", "text": text}))

    async def push_notice(self, text: str) -> None:
        """A status line for the calling screen, e.g. "Your family has been notified" (hub/notify.py)."""
        await self._send(json.dumps({"type": "notice", "text": text}))

    async def push_listening(self, on: bool) -> None:
        """Someone is speaking right now: the face shows it is listening."""
        await self._send(json.dumps({"type": "listening", "on": on}))

    def _payload(self) -> str:
        return json.dumps({"type": "state", "debug": self.debug, **self.state})

    async def _broadcast(self) -> None:
        await self._send(self._payload())

    async def _send(self, payload: str) -> None:
        for ws in list(self._clients):
            try:
                await ws.send_str(payload)
            except ConnectionError:
                self._clients.discard(ws)

    async def _ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=15)
        await ws.prepare(request)
        self._clients.add(ws)
        await ws.send_str(self._payload())
        try:
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                try:
                    data = json.loads(msg.data)
                except ValueError:
                    continue
                if not isinstance(data, dict):
                    continue
                try:
                    await self._handle(data)
                except Exception:  # noqa: BLE001 - a failing handler must not drop the touchscreen's socket
                    log.exception("ui message failed")
        finally:
            self._clients.discard(ws)
        return ws

    async def _handle(self, data: dict) -> None:
        if data.get("type") == "action" and data.get("action") in ACTIONS:
            action = {"ts": time.time(), "action": data["action"]}
            target = data.get("target")
            if isinstance(target, str) and target.strip():
                action["target"] = target.strip()[:MAX_TARGET]
            log.info("ui action: %s", action["action"])
            if self.on_action:
                await self.on_action(action)
        elif (data.get("type") == "say" and self.debug and self.on_say and isinstance(data.get("text"), str)
              and data["text"].strip()):
            await self.on_say(data["text"].strip()[:200])
        elif data.get("type") == "debug" and self.debug and self.on_debug and isinstance(data.get("mode"), str):
            await self.on_debug(data["mode"])
        elif data.get("type") == "debug" and self.debug and data.get("mode") in MODES:
            countdown = FALL_COUNTDOWN_S if data["mode"] == "fall_alert" else None
            mode = data["mode"]
            await self.push_state(mode, MESSAGES[mode], self.state.get("hr_bpm"), countdown)


# The line shown for each mode (hub/brain.py uses it too).
MESSAGES = {
    "ok": "I'm right here with you",
    "stress": "Let's take a slow breath together",
    "breathing": "Breathe with me",
    "calling": "I'm getting someone to help you",
    "fall_alert": "Are you alright?",
    "guiding": "Come back to me, I'm over here",
    "describe": "Let me look around",
    "find": "Let me think where it was",
}
