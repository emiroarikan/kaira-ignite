"""OAK-D Lite detector: `PresenceEvent(x, distance_m)` while someone is in view (T-26, D-013) and a
`SceneSnapshot` of everything it sees about once a second (T-19, describe and find).

The network runs on the camera itself (YOLOv6-nano, COCO), so the host only reads boxes. If several people
are in view we follow the biggest box, which is usually the closest person. No person: no PresenceEvent.

Depth: a SpatialDetectionNetwork plus StereoDepth (CAM_B / CAM_C) gives every box a position in mm, so
`distance_m` is its z. If that pipeline cannot be built the plain 2D network runs instead (distance None).

    python -m hub --mock --oak          # the companion's eyes follow you; camera view at /camera
    python -m vision.oak                # just print what the camera sees
    python -m vision.oak --debug-fall   # also print the box ratio per frame, for tuning vision/fall.py

With `preview=True` the frame the network saw is kept as a JPEG with the boxes drawn on (`latest_jpeg`):
grey for every person, green for the one the eyes follow. The hub serves it at /camera.

depthai is imported inside `run`, so the hub still starts without it (AGENTS.md rule 2).
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Callable, Optional

from hub.messages import FallEvent, PresenceEvent, SceneSnapshot, SeenObject

from .fall import CameraFallDetector

log = logging.getLogger(__name__)

MODEL = "yolov6-nano"  # Luxonis model zoo; downloaded and cached on the first run (needs internet once)
SNAPSHOT_PERIOD_S = 1.0


# ---- pure parts (unit-tested; no camera needed) ----
def distance_m(det) -> Optional[float]:
    """Distance in metres from a spatial detection (z in mm); None for a 2D detection or no depth reading."""
    coords = getattr(det, "spatialCoordinates", None)
    z = getattr(coords, "z", None)
    if z is None or not z > 0:  # 0 means the stereo camera had no reading there
        return None
    return round(z / 1000.0, 2)


def label_name(det, labels: list) -> str:
    i = det.label
    if 0 <= i < len(labels):
        return str(labels[i])
    return str(getattr(det, "labelName", "") or i)


def centre_x(det) -> float:
    """Centre of the box in the image, -1 (left) .. 1 (right)."""
    return max(-1.0, min(1.0, det.xmin + det.xmax - 1.0))


def seen_objects(detections: list, labels: list, min_conf: float) -> list[SeenObject]:
    return [SeenObject(label=label_name(d, labels), confidence=round(float(d.confidence), 2),
                       x=round(centre_x(d), 3), distance_m=distance_m(d),
                       box=tuple(round(float(max(0.0, min(1.0, v))), 3) for v in (d.xmin, d.ymin, d.xmax, d.ymax)))
            for d in detections if d.confidence >= min_conf]


def box_text(name: str, confidence: float, dist: Optional[float]) -> str:
    return f"{name} {confidence:.0%}" + (f" {dist:.1f} m" if dist is not None else "")


class Throttle:
    """True at most once per `period_s` (the snapshot rate)."""

    def __init__(self, period_s: float) -> None:
        self.period_s, self._last = period_s, None

    def due(self, now: float) -> bool:
        if self._last is None or now - self._last >= self.period_s:
            self._last = now
            return True
        return False


class OakPresence:
    def __init__(self, publish: Callable[[object], None], model: str = MODEL, min_conf: float = 0.5,
                 fps: float = 10.0, smooth: float = 0.5, preview: bool = False,
                 fall: Optional[CameraFallDetector] = None, debug_fall: bool = False) -> None:
        self.publish, self.model, self.min_conf, self.fps = publish, model, min_conf, fps
        self.preview = preview
        self.fall = fall or CameraFallDetector()  # T-07: the followed person goes down and stays down
        self.debug_fall = debug_fall
        self.latest_jpeg: bytes | None = None  # preview frame, replaced (never mutated) by the camera thread
        self.latest_depth_jpeg: bytes | None = None  # stereo depth coloured (near red, far blue), same rules
        self.wanted: Callable[[], bool] = lambda: True  # is anyone watching the preview? (no: skip drawing and JPEG)
        self.capture_context = False
        self._context_jpeg: tuple[float, bytes] | None = None
        self._frames: dict[int, object] = {}
        self.smooth = smooth  # 0: raw position, closer to 1: steadier but slower eyes
        self._x: float | None = None
        self._stop = False
        self.spatial = True   # stereo depth; switched off for good if that pipeline cannot be built
        self._labels: list = []
        self._snapshots = Throttle(SNAPSHOT_PERIOD_S)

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

    def _detect(self, emit: Callable[[object], None]) -> None:
        import depthai as dai

        # dai.Pipeline() itself raises when no camera is attached. Without this check that looked like "the
        # spatial pipeline cannot be built", and a camera plugged in later would run 2D only (no distances) for good.
        if not dai.Device.getAllAvailableDevices():
            raise RuntimeError("no OAK camera found")
        self._frames.clear()  # sequence numbers restart with a new pipeline: old frames must not pair with new boxes
        built = False  # True once the graph exists; a start() failure (no device) is not a build failure
        try:
            with dai.Pipeline() as pipeline:
                nn = self._build(dai, pipeline, self.spatial)
                self._labels = nn.getClasses() or []
                person = self._labels.index("person") if "person" in self._labels else 0
                q = nn.out.createOutputQueue(maxSize=4, blocking=False)
                frames = nn.passthrough.createOutputQueue(maxSize=4, blocking=False) if self._preview_ok() else None
                depth = (nn.passthroughDepth.createOutputQueue(maxSize=2, blocking=False)
                         if frames is not None and self.spatial else None)
                built = True
                pipeline.start()
                log.info("OAK camera: detection running (%s, %s)", self.model,
                         "with stereo depth" if self.spatial else "2D only, no distances")
                while pipeline.isRunning() and not self._stop:
                    msg = q.tryGet()
                    if msg is None:
                        time.sleep(0.01)
                        continue
                    self._on_detections(msg.detections, person, emit)
                    if frames is not None:
                        self._draw(frames, msg, person)
                    if depth is not None:
                        self._draw_depth(depth)
        except Exception as e:
            if built or not self.spatial:
                raise  # no device, or a problem while running: run() retries
            log.warning("OAK camera: spatial pipeline failed (%s); falling back to 2D detection, no distances", e)
            self.spatial = False

    def _build(self, dai, pipeline, spatial: bool):
        """The detection node: spatial (boxes with x, y, z in mm) or plain 2D."""
        cam = pipeline.create(dai.node.Camera).build()
        model = dai.NNModelDescription(self.model)
        if not spatial:
            return pipeline.create(dai.node.DetectionNetwork).build(cam, model, fps=self.fps)
        left = pipeline.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_B)
        right = pipeline.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_C)
        stereo = pipeline.create(dai.node.StereoDepth)
        left.requestOutput((640, 400)).link(stereo.left)
        right.requestOutput((640, 400)).link(stereo.right)
        stereo.setDepthAlign(dai.CameraBoardSocket.CAM_A)  # depth in the colour camera's view, like the boxes
        stereo.setLeftRightCheck(True)
        nn = pipeline.create(dai.node.SpatialDetectionNetwork).build(cam, stereo, model, fps=self.fps)
        nn.setBoundingBoxScaleFactor(0.5)  # take the depth from the middle of the box, not its edges
        nn.setDepthLowerThreshold(300)     # mm; closer or farther readings are noise
        nn.setDepthUpperThreshold(8000)
        return nn

    def _on_detections(self, detections: list, person: int, emit: Callable[[object], None]) -> None:
        """One frame of detections in: a PresenceEvent for the followed person, a SceneSnapshot once a second."""
        now = time.time()
        best = self._biggest_person(detections, person)
        conf = self.fall.update(now, None if best is None else (best.xmin, best.ymin, best.xmax, best.ymax),
                                None if best is None else distance_m(best))
        if self.debug_fall and best is not None:
            print(f"fall: ratio {self.fall.last_ratio:.2f}  height {best.ymax - best.ymin:.2f}  "
                  f"centre y {(best.ymin + best.ymax) / 2:.2f}  state {self.fall.state}")
        if conf is not None:
            emit(FallEvent(ts=now, confidence=conf, source="camera"))
        if best is None:
            self._x = None
        else:
            x = centre_x(best)
            self._x = x if self._x is None else self.smooth * self._x + (1 - self.smooth) * x
            emit(PresenceEvent(ts=now, x=round(self._x, 3), distance_m=distance_m(best)))
        if self._snapshots.due(now):
            emit(SceneSnapshot(ts=now, objects=seen_objects(detections, self._labels, self.min_conf)))

    def _people(self, detections: list, person: int) -> list:
        return [d for d in detections if d.label == person and d.confidence >= self.min_conf]

    def _biggest_person(self, detections: list, person: int):
        people = self._people(detections, person)
        return max(people, key=lambda d: (d.xmax - d.xmin) * (d.ymax - d.ymin)) if people else None

    def _pick(self, detections: list, person: int) -> float | None:
        """Centre of the biggest person box, -1 (left of the image) .. 1 (right)."""
        d = self._biggest_person(detections, person)
        return None if d is None else centre_x(d)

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

    def note_frame_shape(self, width: int, height: int) -> None:
        """The network's input frame (passthrough): the boxes are normalised to it, so the fall detector needs its
        width / height to tell a standing box from a lying one (16:9 inputs read 1.33x too tall at 4:3)."""
        if width > 0 and height > 0 and abs(self.fall.aspect - width / height) > 0.01:
            self.fall.aspect = width / height
            log.info("OAK camera: network input %dx%d, fall detector aspect %.2f", width, height, self.fall.aspect)

    def context_frame(self) -> bytes | None:
        """Return one recent unannotated JPEG for a visual question."""
        frame = self._context_jpeg
        return frame[1] if frame and time.monotonic() - frame[0] <= 2.5 else None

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
        self.note_frame_shape(f.getWidth(), f.getHeight())
        preview = self.wanted()
        now = time.monotonic()
        context_due = self.capture_context and (
            self._context_jpeg is None or now - self._context_jpeg[0] >= 1.0
        )
        if not preview and not context_due:
            return
        img = f.getCvFrame()
        if context_due:
            ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 78])
            if ok:
                self._context_jpeg = (now, buf.tobytes())
        if not preview:
            return
        h, w = img.shape[:2]
        best = self._biggest_person(msg.detections, person)
        for d in msg.detections:
            if d.confidence < self.min_conf:
                continue
            if d.label == person:  # green: the one the eyes follow, grey: other people
                colour, thick = ((80, 220, 120), 3) if d is best else ((170, 170, 170), 1)
            else:  # everything else the scene snapshot knows about
                colour, thick = (230, 170, 60), 1
            p1, p2 = (int(d.xmin * w), int(d.ymin * h)), (int(d.xmax * w), int(d.ymax * h))
            cv2.rectangle(img, p1, p2, colour, thick)
            cv2.putText(img, box_text(label_name(d, self._labels), d.confidence, distance_m(d)),
                        (p1[0] + 4, max(14, p1[1] - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, colour, 1, cv2.LINE_AA)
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

    def _draw_depth(self, q) -> None:
        """Colour the newest stereo depth frame for /camera: near red, far blue, no reading black."""
        got = q.tryGetAll()
        if not got or not self.wanted():
            return
        import cv2
        import numpy as np

        d = got[-1].getFrame()  # uint16, mm, aligned to the colour camera
        near, far = 300, 8000   # the same range the detector trusts (_build)
        img = np.clip((far - d.astype(np.float32)) / (far - near) * 255, 0, 255).astype(np.uint8)
        img = cv2.applyColorMap(img, cv2.COLORMAP_JET)
        img[(d < near) | (d > far)] = 0
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 70])
        if ok:
            self.latest_depth_jpeg = buf.tobytes()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s", datefmt="%H:%M:%S")

    def show(ev: object) -> None:
        if isinstance(ev, SceneSnapshot):
            print("scene: " + ", ".join(f"{o.label} {o.x:+.2f}" + (f" {o.distance_m} m" if o.distance_m else "")
                                        for o in ev.objects))
        else:
            far = f" {ev.distance_m} m" if ev.distance_m else ""
            print(f"person at x={ev.x:+.2f}{far}  "
                  + "".join("#" if i == round((ev.x + 1) * 20) else "." for i in range(41)))

    import sys

    if {"-h", "--help"} & set(sys.argv[1:]):
        print(__doc__)
        sys.exit(0)
    try:
        asyncio.run(OakPresence(show, debug_fall="--debug-fall" in sys.argv).run())
    except KeyboardInterrupt:
        pass
