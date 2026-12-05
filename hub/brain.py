"""Decision logic: a state machine with no I/O and no clock of its own (time comes from the messages
and from ``tick``), so tests run instantly. T-05 (stress) and the fall flow live here.

    brain = Brain()
    out = brain.handle(msg)      # EarableFeatures | FallEvent | UiAction | PresenceEvent -> messages to publish
    out = brain.tick(now)        # call about once per second; always returns the current UiState

States match the screen modes: ok, stress, breathing, fall_alert, calling (guiding is not used yet).
The companion side (T-26, D-013, D-014) lives here too: warm wording, the face's expression, greeting the
person when they come back into view, and check-ins and breathing sessions the person starts themselves.
"""
from __future__ import annotations

import logging
import math
import statistics
import time
from dataclasses import dataclass
from typing import Optional

from earable.messages import EarableFeatures

from .messages import CallRequest, FallEvent, PresenceEvent, SpeakRequest, StressEvent, UiAction, UiState

log = logging.getLogger(__name__)

MESSAGES = {
    "ok": "I'm right here with you",
    "stress": "Let's take a slow breath together",
    "breathing": "Breathe with me",
    "fall_alert": "Are you alright?",
    "calling": "I'm getting someone to help you",
    "guiding": "Come back to me, I'm over here",
}

# The face when nothing special is going on in a mode; a short-lived expression can override it.
EXPRESSIONS = {
    "ok": "neutral",
    "stress": "listening",
    "breathing": "calm",
    "fall_alert": "concerned",
    "calling": "concerned",
    "guiding": "listening",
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
    relax_s: float = 60.0            # breathing session the person starts themselves
    greet_after_s: float = 120.0     # nobody seen for this long: greet the person when they come back
    gaze_stale_s: float = 2.0        # no PresenceEvent for this long: the eyes stop following
    expression_s: float = 6.0        # how long a short-lived expression (happy, listening) stays

    @classmethod
    def demo(cls) -> "BrainConfig":
        """Short timers so the demo and the mock run do not wait a minute for a baseline."""
        return cls(baseline_s=8, baseline_min_samples=6, stress_hold_s=4, stress_intro_s=4,
                   recover_hold_s=4, cooldown_s=20, relax_s=40, greet_after_s=10)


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
        self._relax_until: Optional[float] = None  # set while a breathing session the person asked for runs
        self._seen_ts: Optional[float] = None       # last PresenceEvent
        self._gaze: Optional[float] = None
        self._ui_ts = 0.0
        self._expr: Optional[str] = None
        self._expr_until = 0.0

    # ---- input ----
    def handle(self, msg: object) -> list:
        if isinstance(msg, EarableFeatures):
            return self._features(msg)
        if isinstance(msg, FallEvent):
            return self._fall(msg)
        if isinstance(msg, UiAction):
            return self._action(msg)
        if isinstance(msg, PresenceEvent):
            return self._presence(msg)
        return []

    def tick(self, now: float) -> list:
        out: list = []
        c = self.cfg
        if self._hr is not None and now - self._hr_ts > c.stale_s:
            self._above_since = None
            self._below_since = None
        if self.mode == "stress" and now - self._mode_since >= c.stress_intro_s:
            out += self._enter("breathing", now, "Breathe in slowly through your nose, and gently out. "
                                                 "I'm right here with you.")
        elif self.mode == "breathing" and self._relax_until is not None:
            if now >= self._relax_until:
                self._relax_until = None
                out += self._enter("ok", now, "That was lovely. I hope you feel a little lighter now.",
                                   expr="happy")
        elif self.mode == "breathing" and now - self._mode_since >= c.breathing_max_s:
            out += self._finish_breathing(now, calmed=False)
        elif self.mode == "fall_alert" and self._deadline is not None:
            if now >= self._deadline:
                self._deadline = None
                out += self._enter("calling", now, "I'm calling someone to help you now. Stay still, "
                                                   "you're not alone.", urgent=True)
                out.append(CallRequest(ts=now, reason="no answer after a fall"))
            elif now - self._last_prompt >= c.fall_prompt_every_s:
                self._last_prompt = now
                out.append(SpeakRequest(ts=now, text="Can you hear me? If you're alright, tap I'm okay.",
                                        priority="urgent"))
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
        elif self.mode == "breathing" and self._relax_until is None:  # a session they asked for runs its time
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
        return [event] + self._enter("stress", now, "Your heart is racing a little. That's alright, I'm here. "
                                                    "Let's slow down together.")

    def _finish_breathing(self, now: float, calmed: bool) -> list:
        self._cooldown_until = now + self.cfg.cooldown_s
        if calmed:
            return self._enter("ok", now, "Well done. Your heart is calmer now. That was lovely.", expr="happy")
        return self._enter("ok", now, "Let's rest there for now. I'm right here if you need me.")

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
        return self._enter("fall_alert", now, "Oh! Are you alright? If you can, tap I'm okay.", urgent=True)

    # ---- vision: presence and gaze ----
    def _presence(self, p: PresenceEvent) -> list:
        c, now = self.cfg, p.ts
        back = self._seen_ts is None or now - self._seen_ts >= c.greet_after_s
        self._seen_ts, self._gaze = now, max(-1.0, min(1.0, -p.x))  # mirrored: the camera faces the person
        if back and self.mode == "ok":
            log.info("person arrived")
            return self._say(now, f"{_greeting(now)}! It's lovely to see you.", "happy")
        if now - self._ui_ts >= 0.25:  # let the eyes follow, but not faster than 4 screen updates a second
            return [self._ui(now)]
        return []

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
            self._relax_until = None
            if fell:
                return self._enter("ok", now, "Oh, I'm so glad you're okay. I'll stay right here.", expr="happy")
            return self._enter("ok", now, "Alright. I'm here whenever you need me.")
        if a.action == "call" and self.mode != "calling":
            self._deadline = None
            self._relax_until = None
            return self._enter("calling", now, "Of course. I'm calling for help now.", urgent=True) + [
                CallRequest(ts=now, reason="call button")]
        if self.mode != "ok":
            return []  # the companion buttons only work when nothing else is going on
        if a.action == "check_in":
            return self._say(now, self._check_in_text(now), "listening")
        if a.action == "relax":
            self._relax_until = now + self.cfg.relax_s
            self._cooldown_until = now + self.cfg.relax_s + self.cfg.cooldown_s
            return self._enter("breathing", now, "Let's breathe together. In slowly through your nose, "
                                                 "and gently out.")
        if a.action == "describe":  # T-19: vision answers this; until it does, say so honestly
            return self._say(now, "I'm sorry, my eyes aren't ready yet. Ask me again a little later.", "listening")
        return []

    def _check_in_text(self, now: float) -> str:
        if not self._hr_fresh(now):
            return "I'm here with you. I can't feel your heartbeat right now. Is the earphone in?"
        steady = self.baseline is None or self._hr / self.baseline < self.cfg.stress_ratio
        how = "nice and steady" if steady else "a little quick"
        return f"I'm here with you. Your heart is {how}, at {round(self._hr)} beats a minute."

    # ---- helpers ----
    def _enter(self, mode: str, now: float, say: str, urgent: bool = False, expr: Optional[str] = None) -> list:
        log.info("mode %s -> %s", self.mode, mode)
        self.mode, self._mode_since = mode, now
        self._above_since = self._below_since = None
        self._expr_until = 0.0
        if mode != "breathing":
            self._relax_until = None
        if expr:
            return self._say(now, say, expr, urgent)
        return [SpeakRequest(ts=now, text=say, priority="urgent" if urgent else "normal", interrupt=urgent),
                self._ui(now)]

    def _say(self, now: float, text: str, expr: str, urgent: bool = False) -> list:
        """Speak without changing the mode; the face shows `expr` for a few seconds."""
        self._expr, self._expr_until = expr, now + self.cfg.expression_s
        return [SpeakRequest(ts=now, text=text, priority="urgent" if urgent else "normal", interrupt=urgent),
                self._ui(now)]

    def _hr_fresh(self, now: float) -> bool:
        return self._hr is not None and now - self._hr_ts <= self.cfg.stale_s

    def _ui(self, now: float) -> UiState:
        self._ui_ts = now
        countdown = None
        if self.mode == "fall_alert" and self._deadline is not None:
            countdown = max(0, math.ceil(self._deadline - now))
        seen = self._seen_ts is not None and now - self._seen_ts <= self.cfg.gaze_stale_s
        expr = self._expr if now < self._expr_until else EXPRESSIONS[self.mode]
        return UiState(ts=now, mode=self.mode, message=MESSAGES[self.mode],
                       hr_bpm=round(self._hr) if self._hr_fresh(now) else None, countdown_s=countdown,
                       expression=expr, gaze_x=round(self._gaze, 2) if seen else None)


def _greeting(ts: float) -> str:
    hour = time.localtime(ts).tm_hour
    if 5 <= hour < 12:
        return "Good morning"
    if 12 <= hour < 18:
        return "Good afternoon"
    return "Good evening" if 18 <= hour < 23 else "Hello"
