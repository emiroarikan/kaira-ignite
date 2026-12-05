"""Fall detection from the camera (T-07): the followed person's box turns from upright to lying and stays down.

Pure logic, no camera: `CameraFallDetector.update(ts, box, distance_m)` is called once per frame with the box of the
person the eyes follow (normalised xmin, ymin, xmax, ymax) or None when nobody is seen. It returns a confidence
(0.6 .. 0.9) exactly once per fall, else None. `OakPresence` turns that into `FallEvent(source="camera")`.

Pattern (a small state machine, every number is a constructor argument):

    idle      the box was upright (height / width above `upright_ratio`) for `upright_s`; its last upright state
              (centre, height, time) is remembered
    candidate within `transition_s` of that, the box is lying (ratio below `lying_ratio`) and the person went down:
              the centre moved down by `drop_min` of the image height, or the real height (box height times depth, if
              the camera gives one, so walking away does not count) shrank below `shrink_max` of the upright one
    fire      the box stays lying (ratio below `hold_ratio`, centre within `still_move`) for `still_s`
    cooldown  `cooldown_s` of silence after a fire

What must not fire, and why it does not: sitting down (the box stays about as tall as wide or taller, never under
`lying_ratio`), bending over (same, and the person comes back up before `still_s`), walking out of view (the box
clips the image edge, then vanishes: clipped frames cancel everything), a person only partly in the image (a box
touching any edge says nothing about the real shape), a far person (box shorter than `min_height` is ignored, and
an upright state needs `min_upright_height`), someone lying on a sofa from the start (no upright state before).

The box ratio is corrected for the image shape: `aspect` = image width / height (4/3 for the OAK-D Lite colour
camera). If the network stretches or letterboxes the image, set it to what the boxes are normalised against.

UNTESTED ON A REAL CAMERA. The numbers are guesses from geometry plus synthetic sequences. To tune them run
`python -m vision.oak --debug-fall`: it prints ratio, height, centre and the detector state for every frame. Walk,
sit, bend, lie down on purpose and read the ratio: if sitting dips under `lying_ratio`, lower it; if a real
lie-down never gets there, raise it. If the camera looks from high above, lying people look squarer: raise
`lying_ratio` and `hold_ratio`.
"""
from __future__ import annotations

import logging
from typing import Optional

log = logging.getLogger(__name__)

Box = tuple[float, float, float, float]  # xmin, ymin, xmax, ymax, normalised 0..1


class CameraFallDetector:
    def __init__(
        self,
        aspect: float = 4 / 3,
        upright_ratio: float = 1.3,
        lying_ratio: float = 0.9,
        hold_ratio: float = 1.05,
        upright_s: float = 1.0,
        transition_s: float = 1.5,
        still_s: float = 2.0,
        still_move: float = 0.08,
        drop_min: float = 0.10,
        shrink_max: float = 0.6,
        min_height: float = 0.08,
        min_upright_height: float = 0.25,
        edge: float = 0.015,
        lost_s: float = 1.0,
        cooldown_s: float = 20.0,
    ) -> None:
        self.aspect = aspect
        self.upright_ratio, self.lying_ratio, self.hold_ratio = upright_ratio, lying_ratio, hold_ratio
        self.upright_s, self.transition_s, self.still_s, self.still_move = upright_s, transition_s, still_s, still_move
        self.drop_min, self.shrink_max = drop_min, shrink_max
        self.min_height, self.min_upright_height, self.edge = min_height, min_upright_height, edge
        self.lost_s, self.cooldown_s = lost_s, cooldown_s
        self.state = "idle"
        self.last_ratio: Optional[float] = None  # for the debug print
        self._reset()
        self._cool_until = -1e18

    def _reset(self) -> None:
        self.state = "idle"
        self._upright_since: Optional[float] = None
        self._ref: Optional[tuple[float, float, float, float, float, Optional[float]]] = None  # ts, cx, cy, box height, ratio
        self._cand: Optional[tuple[float, float, float, float]] = None  # ts, cx, cy, clarity
        self._anchor: Optional[tuple[float, float]] = None  # centre at the start of the stillness check
        self._last_seen: Optional[float] = None

    # ---- helpers ----
    def ratio(self, box: Box) -> float:
        """Height / width of the box in the real image (normalised coordinates corrected by `aspect`)."""
        x0, y0, x1, y1 = box
        return (y1 - y0) / max(1e-6, (x1 - x0) / self.aspect)

    def _clipped(self, box: Box) -> bool:
        x0, y0, x1, y1 = box
        e = self.edge
        return x0 <= e or y0 <= e or x1 >= 1 - e or y1 >= 1 - e

    # ---- one frame ----
    def update(self, ts: float, box: Optional[Box], distance_m: Optional[float] = None) -> Optional[float]:
        if ts < self._cool_until:
            return None
        if box is None:
            if self._last_seen is not None and ts - self._last_seen > self.lost_s:
                self._reset()  # gone for good (walked out, or the detector lost them): forget everything
            return None
        self._last_seen = ts
        x0, y0, x1, y1 = box
        h, cx, cy = y1 - y0, (x0 + x1) / 2, (y0 + y1) / 2
        ratio = self.ratio(box)
        self.last_ratio = ratio
        if h < self.min_height or self._clipped(box):
            # too small to judge, or only partly in the image: the shape says nothing. A running check ends.
            self._upright_since = None
            if self.state == "candidate":
                self._cancel()
            return None
        real_h = h * distance_m if distance_m else None  # proportional to the real height, whatever the distance

        if self.state == "candidate":
            return self._check_lying(ts, cx, cy, ratio)

        if ratio > self.upright_ratio and h >= self.min_upright_height:
            if self._upright_since is None:
                self._upright_since = ts
            if ts - self._upright_since >= self.upright_s:
                self._ref = (ts, cx, cy, h, ratio, real_h)
            return None
        self._upright_since = None
        if ratio < self.lying_ratio and self._ref is not None and ts - self._ref[0] <= self.transition_s:
            r_ts, r_cx, r_cy, r_h, r_ratio, r_real = self._ref
            # with depth on both sides compare real heights (walking away shrinks the box but not the person)
            shrink = real_h / r_real if real_h is not None and r_real else h / r_h
            drop = cy - r_cy
            if drop >= self.drop_min or shrink <= self.shrink_max:
                clarity = (min(1.0, (r_ratio - ratio) / 2.0) + min(1.0, max(drop, 1 - shrink) / 0.3)) / 2
                self.state, self._cand, self._anchor = "candidate", (ts, cx, cy, clarity), None
        return None

    def _check_lying(self, ts: float, cx: float, cy: float, ratio: float) -> Optional[float]:
        c_ts, c_cx, c_cy, clarity = self._cand  # type: ignore[misc]
        if ratio > self.hold_ratio:
            return self._cancel()  # got up, or was only sitting / bending
        if self._anchor is None and ts - c_ts >= 0.5:  # let the body settle for half a second first
            self._anchor = (cx, cy)
        if self._anchor is not None and max(abs(cx - self._anchor[0]), abs(cy - self._anchor[1])) > self.still_move:
            return self._cancel()  # still moving: crawling, rolling, getting up
        if ts - c_ts >= self.still_s:
            conf = round(0.6 + 0.3 * max(0.0, min(1.0, clarity)), 2)
            log.warning("camera fall: ratio %.2f, confidence %.2f", ratio, conf)
            self._reset()
            self._cool_until = ts + self.cooldown_s
            return conf
        return None

    def _cancel(self) -> None:
        self.state, self._cand, self._anchor = "idle", None, None
        self._ref = None  # needs a fresh upright period before the next candidate
        return None
