"""OAK-D Lite person detector: publishes `PresenceEvent(x)` while someone is in view (T-26, D-013).

The network runs on the camera itself (YOLOv6-nano, COCO), so the host only reads boxes. If several people
are in view we follow the biggest box, which is usually the closest person. No person: nothing is sent.

    python -m hub --mock --oak          # the companion's eyes follow you; camera view at /camera
    python -m vision.oak                # just print what the camera sees

With `preview=True` the frame the network saw is kept as a JPEG with the boxes drawn on (`latest_jpeg`):
grey for every person, green for the one the eyes follow. The hub serves it at /camera.

depthai is imported inside `run`, so the hub still starts without it (AGENTS.md rule 2).
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Callable

from hub.messages import PresenceEvent

log = logging.getLogger(__name__)

MODEL = "yolov6-nano"  # Luxonis model zoo; downloaded and cached on the first run (needs internet once)


class OakPresence:
    def __init__(self, publish: Callable[[object], None], model: str = MODEL, min_conf: float = 0.5,
                 fps: float = 10.0, smooth: float = 0.5, preview: bool = False) -> None:
        self.publish, self.model, self.min_conf, self.fps = publish, model, min_conf, fps
        self.preview = preview
        self.latest_jpeg: bytes | None = None  # preview frame, replaced (never mutated) by the camera thread
        self._frames: dict[int, object] = {}
        self.smooth = smooth  # 0: raw position, closer to 1: steadier but slower eyes
        self._x: float | None = None
        self._stop = False

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        emit = lambda ev: loop.call_soon_threadsafe(self.publish, ev)  # noqa: E731 - the bus is not thread-safe
        try:
            while not self._stop:
                try:
                    await asyncio.to_thread(self._detect, emit)
                except Exception as e:  # unplugged, no device, model download failed: keep the hub running
                    log.warning("OAK camera: %s; retrying in 5 s", e)
                    await asyncio.sleep(5)
        finally:
            self._stop = True  # cancelled: let the camera thread finish

    def _detect(self, emit: Callable[[PresenceEvent], None]) -> None:
        import depthai as dai

        with dai.Pipeline() as pipeline:
            cam = pipeline.create(dai.node.Camera).build()
            nn = pipeline.create(dai.node.DetectionNetwork).build(cam, dai.NNModelDescription(self.model), fps=self.fps)
            labels = nn.getClasses() or []
            person = labels.index("person") if "person" in labels else 0
            q = nn.out.createOutputQueue(maxSize=4, blocking=False)
            frames = nn.passthrough.createOutputQueue(maxSize=4, blocking=False) if self._preview_ok() else None
            pipeline.start()
            log.info("OAK camera: person detection running (%s)", self.model)
            while pipeline.isRunning() and not self._stop:
                msg = q.tryGet()
                if msg is None:
                    time.sleep(0.01)
                    continue
                x = self._pick(msg.detections, person)
                if x is None:
                    self._x = None
                else:
                    self._x = x if self._x is None else self.smooth * self._x + (1 - self.smooth) * x
                    emit(PresenceEvent(ts=time.time(), x=round(self._x, 3)))
                if frames is not None:
                    self._draw(frames, msg, person)

    def _people(self, detections: list, person: int) -> list:
        return [d for d in detections if d.label == person and d.confidence >= self.min_conf]

    def _pick(self, detections: list, person: int) -> float | None:
        """Centre of the biggest person box, -1 (left of the image) .. 1 (right)."""
        people = self._people(detections, person)
        if not people:
            return None
        d = max(people, key=lambda d: (d.xmax - d.xmin) * (d.ymax - d.ymin))
        return max(-1.0, min(1.0, d.xmin + d.xmax - 1.0))

    # ---- preview ----
    def _preview_ok(self) -> bool:
        if not self.preview:
            return False
        try:
            import cv2  # noqa: F401
        except ImportError:
            log.warning("OAK preview needs opencv-python-headless; running without it")
            return False
        return True

    def _draw(self, frames, msg, person: int) -> None:
        """Pair the detections with the frame they came from (same sequence number) and draw the boxes."""
        import cv2

        for f in frames.tryGetAll():
            self._frames[f.getSequenceNum()] = f
        seq = msg.getSequenceNum()
        f = self._frames.pop(seq, None)
        self._frames = {k: v for k, v in self._frames.items() if k > seq}
        if f is None:
            return
        img = f.getCvFrame()
        h, w = img.shape[:2]
        people = self._people(msg.detections, person)
        best = max(people, key=lambda d: (d.xmax - d.xmin) * (d.ymax - d.ymin)) if people else None
        for d in people:
            colour, thick = ((80, 220, 120), 3) if d is best else ((170, 170, 170), 1)
            p1, p2 = (int(d.xmin * w), int(d.ymin * h)), (int(d.xmax * w), int(d.ymax * h))
            cv2.rectangle(img, p1, p2, colour, thick)
            cv2.putText(img, f"person {d.confidence:.0%}", (p1[0] + 4, max(14, p1[1] - 6)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, colour, 1, cv2.LINE_AA)
        if best is not None and self._x is not None:
            cx = int((self._x + 1) / 2 * w)
            cv2.line(img, (cx, 0), (cx, h), (80, 220, 120), 1)
            label = f"x {self._x:+.2f}   eyes look {'right' if self._x < 0 else 'left'} on the screen"
        else:
            label = "nobody in view: eyes wander"
        cv2.putText(img, label, (8, h - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])
        if ok:
            self.latest_jpeg = buf.tobytes()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s", datefmt="%H:%M:%S")

    def show(ev: PresenceEvent) -> None:
        print(f"person at x={ev.x:+.2f}  " + "".join("#" if i == round((ev.x + 1) * 20) else "." for i in range(41)))

    try:
        asyncio.run(OakPresence(show).run())
    except KeyboardInterrupt:
        pass
