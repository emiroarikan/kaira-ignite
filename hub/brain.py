"""Decision logic: a state machine with no I/O and no clock of its own (time comes from the messages
and from ``tick``), so tests run instantly. T-05 (stress) and the fall flow live here.

    brain = Brain()
    out = brain.handle(msg)      # EarableFeatures | FallEvent | UiAction -> list of messages to publish
    out = brain.tick(now)        # call about once per second; always returns the current UiState

States match the screen modes: ok, stress, breathing, fall_alert, calling (guiding is not used yet).
"""
from __future__ import annotations

import logging
import math
import statistics
from dataclasses import dataclass
from typing import Optional

from earable.messages import EarableFeatures

from .messages import CallRequest, FallEvent, SpeakRequest, StressEvent, UiAction, UiState

log = logging.getLogger(__name__)

MESSAGES = {
    "ok": "All good",
    "stress": "Let's slow down and breathe together",
    "breathing": "Breathe with the circle",
    "fall_alert": "Are you okay?",
    "calling": "Calling for help",
    "guiding": "Please come back to the station",
}


@dataclass
class BrainConfig:
    baseline_s: float = 60.0         # time spent learning the resting heart rate
    baseline_min_samples: int = 20
    stress_ratio: float = 1.20       # heart rate over baseline x this counts as raised
    stress_hold_s: float = 10.0      # ... for this long before we react
    stress_intro_s: float = 5.0      # "stress" screen before the breathing exercise starts
    recover_ratio: float = 1.08      # calm again below baseline x this
    recover_hold_s: float = 5.0
    breathing_max_s: float = 120.0
    cooldown_s: float = 60.0         # no new stress alert for this long after one
    min_quality: float = 0.3         # ignore heart rate below this signal quality
    max_motion: float = 0.5          # ... or above this motion level
    stale_s: float = 10.0            # no valid heart rate for this long: show "--", reset the hold timer
    fall_min_conf: float = 0.5
    fall_countdown_s: int = 20
    fall_countdown_both_s: int = 10  # camera and IMU both saw it
    fall_window_s: float = 10.0
    fall_ignore_after_ok_s: float = 15.0
    fall_prompt_every_s: float = 7.0

    @classmethod
    def demo(cls) -> "BrainConfig":
        """Short timers so the demo and the mock run do not wait a minute for a baseline."""
        return cls(baseline_s=8, baseline_min_samples=6, stress_hold_s=4, stress_intro_s=4,
                   recover_hold_s=4, cooldown_s=20)


class Brain:
    def __init__(self, cfg: Optional[BrainConfig] = None) -> None:
        self.cfg = cfg or BrainConfig()
        self.mode = "ok"
        self.baseline: Optional[float] = None
        self._base_samples: list[tuple[float, float]] = []
        self._hr: Optional[float] = None
        self._hr_ts = 0.0
        self._above_since: Optional[float] = None
        self._below_since: Optional[float] = None
        self._cooldown_until = 0.0
        self._mode_since = 0.0
        self._deadline: Optional[float] = None
        self._last_prompt = 0.0
        self._fall_seen: dict[str, float] = {}
        self._fall_ignore_until = 0.0

    # ---- input ----
    def handle(self, msg: object) -> list:
        if isinstance(msg, EarableFeatures):
            return self._features(msg)
        if isinstance(msg, FallEvent):
            return self._fall(msg)
        if isinstance(msg, UiAction):
            return self._action(msg)
        return []

    def tick(self, now: float) -> list:
        out: list = []
        c = self.cfg
        if self._hr is not None and now - self._hr_ts > c.stale_s:
            self._above_since = None
            self._below_since = None
        if self.mode == "stress" and now - self._mode_since >= c.stress_intro_s:
            out += self._enter("breathing", now, "Breathe in slowly, and out. I'm right here with you.")
        elif self.mode == "breathing" and now - self._mode_since >= c.breathing_max_s:
            out += self._finish_breathing(now, calmed=False)
        elif self.mode == "fall_alert" and self._deadline is not None:
            if now >= self._deadline:
                self._deadline = None
                out += self._enter("calling", now, "I am calling for help now.", urgent=True)
                out.append(CallRequest(ts=now, reason="no answer after a fall"))
            elif now - self._last_prompt >= c.fall_prompt_every_s:
                self._last_prompt = now
                out.append(SpeakRequest(ts=now, text="Are you okay? Please tap the button.", priority="urgent"))
        return out + [self._ui(now)]

    # ---- earable: stress (T-05) ----
    def _features(self, f: EarableFeatures) -> list:
        c, now = self.cfg, f.ts
        valid = (f.hr_bpm is not None and f.quality >= c.min_quality
                 and (f.motion_level or 0.0) <= c.max_motion)
        if not valid:
            return []  # the earphone is out, or the person moves: ignore the vitals
        self._hr, self._hr_ts = f.hr_bpm, now
        if self.baseline is None:
            self._base_samples.append((now, f.hr_bpm))
            if now - self._base_samples[0][0] >= c.baseline_s and len(self._base_samples) >= c.baseline_min_samples:
                self.baseline = statistics.median(h for _, h in self._base_samples)
                log.info("baseline heart rate: %.0f bpm", self.baseline)
            return []
        ratio = f.hr_bpm / self.baseline
        if self.mode == "ok":
            if ratio >= c.stress_ratio:
                self._above_since = self._above_since if self._above_since is not None else now
                if now - self._above_since >= c.stress_hold_s and now >= self._cooldown_until:
                    return self._start_stress(now, ratio)
            else:
                self._above_since = None
        elif self.mode == "breathing":
            if ratio <= c.recover_ratio:
                self._below_since = self._below_since if self._below_since is not None else now
                if now - self._below_since >= c.recover_hold_s:
                    return self._finish_breathing(now, calmed=True)
            else:
                self._below_since = None
        return []

    def _start_stress(self, now: float, ratio: float) -> list:
        self._above_since = None
        score = min(1.0, max(0.0, (ratio - 1.0) / 0.5))
        level = "high" if ratio >= 1.4 else "medium" if ratio >= 1.3 else "low"
        event = StressEvent(ts=now, level=level, score=score,
                            reason=f"HR {round((ratio - 1) * 100)}% over baseline for {self.cfg.stress_hold_s:.0f} s")
        return [event] + self._enter("stress", now, "I notice your heart is beating fast. Let's slow down and breathe together.")

    def _finish_breathing(self, now: float, calmed: bool) -> list:
        self._cooldown_until = now + self.cfg.cooldown_s
        text = "Well done. Your heart is calmer now." if calmed else "That is enough for now. Tell me if you need anything."
        return self._enter("ok", now, text)

    # ---- fall ----
    def _fall(self, e: FallEvent) -> list:
        c, now = self.cfg, e.ts
        if e.confidence < c.fall_min_conf or now < self._fall_ignore_until or self.mode == "calling":
            return []
        self._fall_seen[e.source] = now
        both = sum(1 for t in self._fall_seen.values() if now - t <= c.fall_window_s) >= 2
        total = c.fall_countdown_both_s if both else c.fall_countdown_s
        if self.mode == "fall_alert":
            if both and self._deadline is not None:
                self._deadline = min(self._deadline, now + total)  # a second source: less waiting
            return [self._ui(now)]
        self._deadline = now + total
        self._last_prompt = now
        return self._enter("fall_alert", now, "Are you okay? If you can, tap the button.", urgent=True)

    # ---- screen ----
    def _action(self, a: UiAction) -> list:
        now = a.ts
        if a.action == "im_ok" and self.mode != "ok":
            fell = self.mode in ("fall_alert", "calling")
            if fell:
                self._fall_ignore_until = now + self.cfg.fall_ignore_after_ok_s
                self._fall_seen.clear()
            # Also after a fall: the pulse is still up from the scare, and that is not a stress episode.
            self._cooldown_until = now + self.cfg.cooldown_s
            self._deadline = None
            return self._enter("ok", now, "Good. I am glad you are okay.")
        if a.action == "call" and self.mode != "calling":
            self._deadline = None
            return self._enter("calling", now, "Calling for help now.", urgent=True) + [
                CallRequest(ts=now, reason="call button")]
        return []

    # ---- helpers ----
    def _enter(self, mode: str, now: float, say: str, urgent: bool = False) -> list:
        log.info("mode %s -> %s", self.mode, mode)
        self.mode, self._mode_since = mode, now
        self._above_since = self._below_since = None
        return [SpeakRequest(ts=now, text=say, priority="urgent" if urgent else "normal", interrupt=urgent),
                self._ui(now)]

    def _ui(self, now: float) -> UiState:
        fresh = self._hr is not None and now - self._hr_ts <= self.cfg.stale_s
        countdown = None
        if self.mode == "fall_alert" and self._deadline is not None:
            countdown = max(0, math.ceil(self._deadline - now))
        return UiState(ts=now, mode=self.mode, message=MESSAGES[self.mode],
                       hr_bpm=round(self._hr) if fresh else None, countdown_s=countdown)
