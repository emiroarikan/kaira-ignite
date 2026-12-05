"""A small digital twin of the room: every thing the camera has seen, where it is now, and what moved.

Pure logic, no I/O; time comes from the snapshots. The brain feeds it every SceneSnapshot and reads it to
describe the room, find things, and draw the live map.

- Positions are metric in the camera frame: `lat` (sideways, + = image right) and `dep` (distance), from image
  x and stereo depth (hub/guide.py). Without depth only the image x is known (dep None).
- Each thing is a Track with a stable id. A detection joins the nearest track of the same label within
  `gate_m`; positions are smoothed, so detector jitter does not move things.
- A new track counts only after `confirm_hits` sightings (one-frame flickers are not things).
- A thing that is not seen any more is kept with its last position (visible False): the room keeps its
  furniture while someone stands in front of it, and "find" can still say where the phone was.
- Moved: a confirmed thing whose smoothed position stays more than `move_m` from where it used to be for
  `move_hold_s`; or a thing that has been gone for `carried_after_s` while a new one of the same kind is confirmed
  elsewhere (it was carried). The new one must be confirmed first, so one false detection never moves a thing.
- People are tracked too (so the brain can leave out the one asking) but forgotten after `person_keep_s`.
- Relations to furniture: "on" when the thing's box stands on the furniture's box in the image (its bottom edge
  inside the furniture box, centre within its width) at a similar depth; else "near" when close in metres.
"""
from __future__ import annotations

import itertools
import json
import math
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from . import guide
from .messages import SceneSnapshot

FURNITURE = ("dining table", "chair", "couch", "bed", "tv", "bench", "sink", "refrigerator", "oven", "toilet")
SURFACES = ("dining table", "chair", "couch", "bed", "bench", "sink", "refrigerator", "oven", "toilet")  # can hold things


@dataclass
class Track:
    id: int
    label: str
    x: float                      # last image x (-1..1, camera coordinates)
    distance_m: Optional[float]   # smoothed depth
    lat: Optional[float]          # smoothed sideways position (m)
    first_ts: float
    ts: float                     # last seen
    hits: int = 1
    near: Optional[str] = None    # a piece of furniture next to it (or under it, see `on`)
    on: bool = False              # standing on `near` (the cup is ON the table), not just next to it
    box: Optional[tuple[float, float, float, float]] = None  # last image box, 0..1
    moved_ts: Optional[float] = None
    _anchor: Optional[tuple[float, float]] = field(default=None, repr=False)  # where it "lives"
    _away_since: Optional[float] = field(default=None, repr=False)

    def pos(self) -> Optional[tuple[float, float]]:
        return None if self.distance_m is None or self.lat is None else (self.lat, self.distance_m)


@dataclass
class WorldEvent:
    kind: str     # "moved" | "appeared"
    track: Track


@dataclass
class WorldConfig:
    hfov_deg: float = guide.HFOV_DEG
    min_conf: float = 0.5
    gate_m: float = 0.6           # a detection joins a track of the same label this close
    gate_x: float = 0.15          # ... or this close in image x, when there is no depth
    smooth: float = 0.6           # weight of the old position (0 = raw)
    confirm_hits: int = 2
    move_m: float = 0.4
    move_hold_s: float = 2.0
    visible_s: float = 3.0        # not seen for this long: shown as remembered, not as in view
    carried_after_s: float = 2.0  # gone this long and the same kind is confirmed elsewhere: it was carried
    person_keep_s: float = 3.0
    flicker_keep_s: float = 600.0  # seen once: kept for "find" (held up briefly) but never drawn on the map
    forget_s: float = 6 * 3600.0
    near_dx_m: float = 0.5        # "near the table": within this sideways and near_dd_m in depth
    near_dd_m: float = 0.6
    on_dd_m: float = 0.8          # "on the table": boxes stacked in the image and depths this close


class WorldModel:
    def __init__(self, cfg: Optional[WorldConfig] = None) -> None:
        self.cfg = cfg or WorldConfig()
        self.tracks: list[Track] = []
        self._ids = itertools.count(1)
        self.last_ts: Optional[float] = None

    # ---- input ----
    def update(self, snap: SceneSnapshot) -> list[WorldEvent]:
        c, now = self.cfg, snap.ts
        self.last_ts = now
        events: list[WorldEvent] = []
        dets = [o for o in snap.objects if o.confidence >= c.min_conf]
        matched: set[int] = set()
        for label in {o.label for o in dets}:
            pairs = []
            mine = [o for o in dets if o.label == label]
            tracks = [t for t in self.tracks if t.label == label]
            for i, o in enumerate(mine):
                for t in tracks:
                    d = self._gap(t, o)
                    if d is not None:
                        pairs.append((d, i, t))
            used_d, used_t = set(), set()
            for d, i, t in sorted(pairs, key=lambda p: p[0]):
                if i in used_d or t.id in used_t:
                    continue
                used_d.add(i)
                used_t.add(t.id)
                events += self._see(t, mine[i], now)
                matched.add(t.id)
            for i, o in enumerate(mine):
                if i in used_d:
                    continue
                t = Track(next(self._ids), label, o.x, o.distance_m, self._lat(o), now, now)
                t._anchor = t.pos()
                self.tracks.append(t)
                matched.add(t.id)
        for t in [t for t in self.tracks if t.id in matched and t.hits == c.confirm_hits and t.label != "person"]:
            old = self._carried(t, now, matched)
            if old is not None:  # the same thing, picked up and put down elsewhere: keep its id and memory
                old.x, old.distance_m, old.lat, old.ts = t.x, t.distance_m, t.lat, now
                old.hits += t.hits
                old._anchor, old._away_since, old.moved_ts = old.pos(), None, now
                self.tracks.remove(t)
                matched.discard(t.id)
                matched.add(old.id)
                events.append(WorldEvent("moved", old))
        self._forget(now)
        furniture = [t for t in self.tracks if t.label in FURNITURE and t.pos()]
        for t in self.tracks:
            if t.id in matched and t.label not in FURNITURE:
                t.near, t.on = self._relation(t, furniture)
        for t in self.tracks:  # newly confirmed things
            if t.id in matched and t.hits == c.confirm_hits and t.label != "person":
                events.append(WorldEvent("appeared", t))
        return events

    # ---- queries ----
    def things(self, now: float, include_people: bool = False) -> list[Track]:
        """Confirmed things plus whatever is in the latest snapshot, nearest first (unknown distance last)."""
        out = [t for t in self.tracks if (t.hits >= self.cfg.confirm_hits or t.ts == self.last_ts)
               and (include_people or t.label != "person")]  # in view right now counts at once
        return sorted(out, key=lambda t: (t.distance_m is None, t.distance_m or 0.0))

    def visible(self, t: Track, now: float) -> bool:
        return now - t.ts <= self.cfg.visible_s

    def best(self, label: str) -> Optional[Track]:
        """Where is my <label>: the most recently seen confirmed one, nearest if seen at the same time."""
        cands = [t for t in self.tracks if t.label == label and t.hits >= self.cfg.confirm_hits]
        if not cands:
            cands = [t for t in self.tracks if t.label == label]
        if not cands:
            return None
        return min(cands, key=lambda t: (-round(t.ts, 1), t.distance_m if t.distance_m is not None else math.inf))

    def map_items(self, now: float, you_id: Optional[int] = None, limit: int = 8, moved_s: float = 6.0,
                  target_id: Optional[int] = None) -> list[dict]:
        """For the screen's map, in VIEWER coordinates (x mirrored: the camera faces the person). The map is the
        station's top view (the camera is on the station); `you_id` marks the person it talks to ("you": True),
        `target_id` the thing being looked for ("target": True, always included)."""
        items, you = [], None
        shown = self.things(now, include_people=True)
        shown += [t for t in self.tracks if t.id == target_id and t not in shown]  # held up once: still the target
        for t in shown:
            if t.label == "person" and not self.visible(t, now):
                continue
            item = {"id": t.id, "label": t.label, "x": round(-self.image_x(t), 2),
                    "distance_m": None if t.distance_m is None else round(t.distance_m, 2),
                    # metres, top view: lat_m sideways (+ = right as seen facing the station), dep_m from the station
                    "lat_m": None if t.lat is None else round(-t.lat, 2),
                    "dep_m": None if t.distance_m is None else round(t.distance_m, 2),
                    "visible": self.visible(t, now), "age_s": round(now - t.ts, 1),
                    "moved": t.moved_ts is not None and now - t.moved_ts <= moved_s}
            if t.near:
                item.update(near=t.near, on=t.on)
            w = self.width_m(t)
            if w is not None:
                item["w_m"] = round(w, 2)
            if t.id == target_id:
                item["target"] = True
            if t.id == you_id:
                you = {**item, "label": "you", "you": True}
            else:
                items.append(item)
        ranked = sorted(items, key=lambda i: (not i.get("target", False), not i["visible"]))
        return ([you] if you else []) + ranked[:limit]

    def width_m(self, t: Track) -> Optional[float]:
        """Real width from the image box and the depth (a table is about 1.2 m); None without both."""
        if t.box is None or not t.distance_m:
            return None
        return (t.box[2] - t.box[0]) * 2 * t.distance_m * math.tan(math.radians(self.cfg.hfov_deg) / 2)

    def image_x(self, t: Track) -> float:
        """Image x of the smoothed position (falls back to the last raw x without depth)."""
        if t.lat is None or not t.distance_m:
            return t.x
        return self.image_x_of(t.lat, t.distance_m)

    def image_x_of(self, lat: float, dep: float) -> float:
        """Image x (-1..1) of a point `lat` metres sideways at `dep` metres."""
        if not dep:
            return 0.0
        return max(-1.0, min(1.0, lat / (dep * math.tan(math.radians(self.cfg.hfov_deg) / 2))))

    # ---- memory on disk: where things were survives a restart of the station ----
    _SAVED = ("id", "label", "x", "distance_m", "lat", "first_ts", "ts", "hits", "near", "on", "box")

    def to_json(self) -> str:
        """Confirmed things (not people) as JSON."""
        keep = [t for t in self.tracks if t.label != "person" and t.hits >= self.cfg.confirm_hits]
        return json.dumps([{k: getattr(t, k) for k in self._SAVED} for t in keep])

    def load_json(self, text: str) -> int:
        """Remembered things from `to_json`; they count as out of sight until seen again. Returns how many."""
        loaded = []
        for d in json.loads(text):
            t = Track(**{k: d.get(k) for k in self._SAVED if k in d})
            t.box = tuple(t.box) if t.box else None
            t._anchor = t.pos()
            loaded.append(t)
        self.tracks = [t for t in self.tracks if t.label == "person"] + loaded
        self._ids = itertools.count(max([t.id for t in self.tracks], default=0) + 1)
        return len(loaded)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(self.to_json())
        os.replace(tmp, path)  # never a half-written file, even if the power goes

    def load(self, path: Path) -> int:
        try:
            return self.load_json(Path(path).read_text())
        except (OSError, ValueError, TypeError):
            return 0

    # ---- helpers ----
    def _lat(self, o) -> Optional[float]:
        return None if o.distance_m is None else guide.lateral_m(o.x, o.distance_m, self.cfg.hfov_deg)

    def _gap(self, t: Track, o) -> Optional[float]:
        """How far a detection is from a track, if it may be the same thing (None: too far)."""
        p, lat = t.pos(), self._lat(o)
        if p is not None and lat is not None:
            d = math.hypot(p[0] - lat, p[1] - o.distance_m)
            return d if d <= self.cfg.gate_m else None
        dx = abs(t.x - o.x)
        return dx if dx <= self.cfg.gate_x else None

    def _see(self, t: Track, o, now: float) -> list[WorldEvent]:
        self._place(t, o, now)
        t.hits += 1
        c, p = self.cfg, t.pos()
        if p is None or t._anchor is None:
            t._anchor = p
            return []
        if math.hypot(p[0] - t._anchor[0], p[1] - t._anchor[1]) > c.move_m:
            t._away_since = t._away_since if t._away_since is not None else now
            if now - t._away_since >= c.move_hold_s:  # it stays in the new place: it moved
                t._anchor, t._away_since, t.moved_ts = p, None, now
                if t.hits > c.confirm_hits and t.label != "person":
                    return [WorldEvent("moved", t)]
        else:
            t._away_since = None
        return []

    def _place(self, t: Track, o, now: float, jump: bool = False) -> None:
        a = 0.0 if jump else self.cfg.smooth
        lat = self._lat(o)
        if o.distance_m is not None and t.distance_m is not None and lat is not None and t.lat is not None:
            t.distance_m = a * t.distance_m + (1 - a) * o.distance_m
            t.lat = a * t.lat + (1 - a) * lat
        else:
            t.distance_m, t.lat = o.distance_m, lat
        t.x, t.ts = o.x, now
        t.box = getattr(o, "box", None) or t.box
        if jump:
            t._anchor, t._away_since = t.pos(), None

    def _carried(self, new: Track, now: float, matched: set[int]) -> Optional[Track]:
        """The one confirmed thing of this kind that has been out of sight for a while, older than the new one:
        probably the same thing, now seen elsewhere. None when there are none or several (then it is a second one)."""
        gone = [t for t in self.tracks if t.label == new.label and t is not new and t.id not in matched
                and t.first_ts < new.first_ts and t.hits >= self.cfg.confirm_hits
                and now - t.ts >= self.cfg.carried_after_s]
        return gone[0] if len(gone) == 1 else None

    def _relation(self, t: Track, furniture: list[Track]) -> tuple[Optional[str], bool]:
        """(furniture label, on) for the piece the thing stands on, else the nearest one next to it; (None, False)."""
        p = t.pos()
        if p is None:
            return None, False
        on = [f for f in furniture if f.label in SURFACES and self._stands_on(t, f)]
        if on:
            return min(on, key=lambda f: abs(f.distance_m - p[1])).label, True
        best, best_d = None, math.inf
        for f in furniture:
            fp = f.pos()
            if f is t or fp is None:
                continue
            dx, dd = abs(fp[0] - p[0]), abs(fp[1] - p[1])
            if dx <= self.cfg.near_dx_m and dd <= self.cfg.near_dd_m and dx + dd < best_d:
                best, best_d = f.label, dx + dd
        return best, False

    def _stands_on(self, t: Track, f: Track) -> bool:
        """Its box rests on the furniture's box (seen from the front: bottom edge inside it, centre within its
        width) and the depths agree, so it is not just in front of or behind it."""
        if t.box is None or f.box is None or f.pos() is None or t.distance_m is None:
            return False
        tx0, ty0, tx1, ty1 = t.box
        fx0, fy0, fx1, fy1 = f.box
        cx = (tx0 + tx1) / 2
        return (fx0 <= cx <= fx1 and fy0 - 0.03 <= ty1 <= fy0 + 0.6 * (fy1 - fy0)
                and abs(t.distance_m - f.distance_m) <= self.cfg.on_dd_m)

    def _forget(self, now: float) -> None:
        c = self.cfg
        self.tracks = [t for t in self.tracks
                       if not (t.label == "person" and now - t.ts > c.person_keep_s)
                       and not (t.hits < c.confirm_hits and now - t.ts > c.flicker_keep_s)  # a flicker
                       and now - t.ts <= c.forget_s]
