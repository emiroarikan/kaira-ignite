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
import re
import time
from collections import deque
from dataclasses import dataclass, replace
from typing import Optional

from earable.messages import EarableFeatures
from ui.server import MESSAGES  # the line on the screen for each mode

from . import guide
from .reminders import Reminder, ReminderSchedule
from .world import Track, WorldConfig, WorldModel
from . import intent
from .messages import (CallRequest, EarableButton, FallEvent, HeadOrientation, LlmReply, LlmRequest, PresenceEvent,
                       SceneSnapshot, SpeakRequest, StressEvent, UiAction, UiState, UserUtterance)

log = logging.getLogger(__name__)

# The face when nothing special is going on in a mode; a short-lived expression can override it.
EXPRESSIONS = {
    "ok": "neutral",
    "stress": "listening",
    "breathing": "calm",
    "fall_alert": "concerned",
    "calling": "concerned",
    "guiding": "listening",
    "describe": "listening",
    "find": "listening",
}

# Fall alert: the second prompt says the call is coming (both are prebaked; they must never wait for the network).
FALL_PROMPT = "Can you hear me? If you're alright, tap I'm okay."
FALL_LAST_PROMPT = "I'm going to call for help in a moment. If you're alright, tap I'm okay."
SORRY = "Sorry, I didn't catch that. You can ask me what's around, or where your phone is."
LOOK_LEAD_IN = "Let me have a look."  # said at once while the language model rewords the answer (prebaked)
# A few ways to say the frequent sentences, used in turn so the station does not sound like a recording
WAKE_REPLIES = ("Yes? I'm listening.", "I'm here. What can I do for you?", "I'm listening. Go ahead.")
THANKS_WORDS = ("You're welcome.", "Any time.", "It's my pleasure.")
CLOSE_WORDS = ("Alright. I'm here whenever you need me.", "Okay. Just call me if you need me.")

# ---- words for what the camera sees (T-19). Everything said or shown uses VIEWER coordinates:
# viewer_x = -camera_x, because the camera faces the person (image left is their right).
NAMES = {"cell phone": "phone", "tv": "television", "dining table": "table", "potted plant": "plant",
         "couch": "sofa", "person": "someone"}
ALIASES = {"phone": "cell phone", "mobile": "cell phone", "mobile phone": "cell phone", "cellphone": "cell phone",
           "smartphone": "cell phone", "television": "tv", "telly": "tv", "table": "dining table",
           "plant": "potted plant", "sofa": "couch", "mug": "cup", "glass": "wine glass",
           "controller": "remote", "remote control": "remote", "tv remote": "remote"}
_VISUAL_QUESTION = re.compile(
    r"\b(can you see|what do you see|do you see|look at|look around|in front|around here|beside|next to"
    r"|on the (table|desk|floor|shelf|counter|wall)|colou?r|what .*look like)\b"
)
_VISUAL_FOLLOWUP = re.compile(r"\b(it|they|them|that|one)\b|\b(what else|which side)\b")

# What the detector (YOLO, COCO classes) can recognise at all. Anything else (keys, glasses, tablets) it can
# never see, so "find" must not promise to remember it.
COCO = {"person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck", "boat", "traffic light",
        "fire hydrant", "stop sign", "parking meter", "bench", "bird", "cat", "dog", "horse", "sheep", "cow",
        "elephant", "bear", "zebra", "giraffe", "backpack", "umbrella", "handbag", "tie", "suitcase", "frisbee",
        "skis", "snowboard", "sports ball", "kite", "baseball bat", "baseball glove", "skateboard", "surfboard",
        "tennis racket", "bottle", "wine glass", "cup", "fork", "knife", "spoon", "bowl", "banana", "apple",
        "sandwich", "orange", "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair", "couch",
        "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse", "remote", "keyboard",
        "cell phone", "microwave", "oven", "toaster", "sink", "refrigerator", "book", "clock", "vase", "scissors",
        "teddy bear", "hair drier", "toothbrush"}
NUMBER_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
                "twelve"]


def friendly(label: str) -> str:
    return NAMES.get(label, label)


def _number(n: int) -> str:
    return NUMBER_WORDS[n] if 0 <= n < len(NUMBER_WORDS) else str(n)


def _with_article(name: str) -> str:
    if name == "someone":
        return name
    return ("an " if name[0] in "aeiou" else "a ") + name


def direction_words(viewer_x: float) -> str:
    if viewer_x < -0.33:
        return "on your left"
    if viewer_x < -0.12:
        return "a little to your left"
    if viewer_x <= 0.12:
        return "in front of you"
    if viewer_x <= 0.33:
        return "a little to your right"
    return "on your right"


def distance_words(d: Optional[float]) -> Optional[str]:
    """'within arm's reach' / 'about one and a half metres'; None when the distance is unknown."""
    if d is None:
        return None
    if d < 0.8:
        return "within arm's reach"
    half = max(2, round(d * 2))  # in half metres, never below one metre here
    whole, odd = divmod(half, 2)
    if not odd:
        return f"about {_number(whole)} metre{'' if whole == 1 else 's'}"
    return f"about {_number(whole)} and a half metres"


def age_words(age_s: float) -> str:
    if age_s < 20:
        return "just now"
    if age_s < 90:
        return "a minute ago"
    if age_s > 3600:
        return "over an hour ago"
    return f"{_number(max(2, round(age_s / 60)))} minutes ago"


@dataclass
class BrainConfig:
    heading_anchor_s: float = 600.0  # an earphone heading aligned to the room is trusted this long (gyro drift)
    listen_window_s: float = 12.0    # after the station spoke, a reply needs no wake word for this long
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
    resp_stale_s: float = 60.0       # a breathing rate older than this is not mentioned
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
    reminder_s: float = 20.0         # a spoken reminder stays on the screen this long (mode ok)
    reminder_snooze_s: float = 600.0  # "not yet" to a reminder: it comes back after this long
    reminder_away_s: float = 300.0   # the camera has seen nobody for this long: hold reminders until someone is back
    describe_s: float = 30.0         # how long the live "what I see" map stays (it updates while open)
    remember_s: float = 900.0        # describe also mentions things out of sight, seen within this time
    moved_say_every_s: float = 4.0   # "The cup has moved." at most this often while the map is open
    find_s: float = 12.0             # ... and the "where is it" screen
    scene_fresh_s: float = 5.0       # older camera snapshots do not count as "now"
    scene_min_conf: float = 0.5
    person_name: str = ""            # PERSON_NAME: greetings use it ("Good morning, Anna!")
    llm: bool = False  # a language model rewords describe answers and answers small talk (hub/llm.py)
    vision_llm: bool = False  # an image-capable agent answers visual fallback questions
    scene_max_objects: int = 10      # on the screen's map
    scene_say_max: int = 4           # said aloud: the nearest few, a long list is hard to follow
    hfov_deg: float = guide.HFOV_DEG  # OAK-D Lite colour camera, for the metric position of things
    step_m: float = guide.STEP_M      # "one small step"
    guide_every_s: float = 4.0        # find: how often the person gets a short update while they walk
    guide_max_s: float = 45.0         # ... and the find screen stays this long at most while guiding
    guide_near_m: float = guide.NEAR_M  # closer than this: found it
    guide_moved_m: float = 0.3        # an update needs the person to have moved this much since the last one
    guide_person_fresh_s: float = 2.0  # the person's position must be this fresh to guide from it

    @classmethod
    def demo(cls) -> "BrainConfig":
        """Short timers so the demo and the mock run do not wait a minute for a baseline."""
        return cls(baseline_s=8, baseline_min_samples=6, stress_hold_s=4, stress_intro_s=4,
                   recover_hold_s=4, cooldown_s=20, relax_s=40, greet_after_s=10)


class Brain:
    def __init__(self, cfg: Optional[BrainConfig] = None, reminders: Optional[ReminderSchedule] = None) -> None:
        self.cfg = cfg or BrainConfig()
        self.reminders = reminders
        self.mode = "ok"
        self.baseline: Optional[float] = None
        self._base_samples: list[tuple[float, float]] = []
        self._hr: Optional[float] = None
        self._hr_ts = 0.0
        self._resp: Optional[tuple[float, float]] = None  # (ts, breaths a minute) from the earphone, at rest only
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
        self._scene: Optional[SceneSnapshot] = None
        self.world = WorldModel(WorldConfig.from_env(hfov_deg=self.cfg.hfov_deg, min_conf=self.cfg.scene_min_conf))
        self._moved_said = 0.0
        self._listen_until = 0.0
        self._reply_wanted = False  # the last sentence asked something: its end (re)opens the reply window
        self._last_chat: tuple[float, str, str] | None = (
            None  # time, request kind, reply
        )
        self._recent_questions: deque[tuple[float, str]] = deque(maxlen=3)
        self._head: Optional[tuple[float, float]] = None            # (ts, yaw_deg) from the earphone
        self._anchor: Optional[tuple[float, float, float]] = None   # (facing angle rad, yaw_deg, ts) when aligned
        self._answer: Optional[str] = None          # describe / find: what was said, shown in large text
        self._scene_ui: Optional[list[dict]] = None
        self._pointer_ui: Optional[dict] = None
        self._find_id: Optional[int] = None         # find: the room-model id of the thing looked for (map target)
        self._live_map_ts = 0.0                     # last map refresh driven by the camera's presence events
        self._person: Optional[tuple[float, float, Optional[float]]] = None  # last PresenceEvent: ts, x, distance
        self._depths: deque = deque(maxlen=5)       # the person's last depth readings: the median drops spikes
        self._reminders_due: list[Reminder] = []    # due but not spoken yet (not a good moment)
        self._reminder_text: Optional[str] = None   # shown while a spoken reminder is up
        self._reminder_until = 0.0
        self._guide: Optional[dict] = None          # find: the person is being walked to the object
        self._asked: Optional[tuple[str, object]] = None  # the yes/no question just asked: ("reminder", r) | ("breathe", None)
        self._snoozed: list[tuple[float, Reminder]] = []  # (due again at, reminder) after "not yet"
        self._turn: dict[str, int] = {}             # which variant of a frequent sentence comes next
        self._llm_ref = 0
        self._llm_wait: Optional[dict] = None       # the LlmRequest waiting for its reply: ref, kind, mode start, expr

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
        if isinstance(msg, SceneSnapshot):
            return self._remember(msg)
        if isinstance(msg, UserUtterance):
            return self._heard(msg)
        if isinstance(msg, HeadOrientation):
            self._head = (msg.ts, msg.yaw_deg)
            return []
        if isinstance(msg, EarableButton):
            return self._button(msg.ts)
        if isinstance(msg, LlmReply):
            return self._llm_reply(msg)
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
        elif self.mode in ("describe", "find"):
            if self.mode == "find" and self._guide is not None:
                out += self._guide_tick(now)
            # the map follows the room (and the person) even between camera snapshots
            self._scene_ui = self._map(now)
            if now - self._mode_since >= (
                    c.describe_s if self.mode == "describe" else c.guide_max_s if self._guide else c.find_s):
                self._enter_quietly("ok", now)
        elif self.mode == "fall_alert" and self._deadline is not None:
            if now >= self._deadline:
                self._deadline = None
                out += self._enter("calling", now, "I'm calling someone to help you now. Stay still, "
                                                   "you're not alone.", urgent=True)
                out.append(CallRequest(ts=now, reason="no answer after a fall"))
            elif now - self._last_prompt >= c.fall_prompt_every_s:
                self._last_prompt = now
                last = self._deadline - now <= c.fall_prompt_every_s  # the call comes before the next prompt
                out.append(SpeakRequest(ts=now, text=FALL_LAST_PROMPT if last else FALL_PROMPT, priority="urgent"))
        if self.reminders is not None:
            self._reminders_due += self.reminders.due(now)
        if self._snoozed:
            self._reminders_due += [r for t, r in self._snoozed if now >= t]
            self._snoozed = [(t, r) for t, r in self._snoozed if now < t]
        if self._reminder_text is not None and now >= self._reminder_until:
            self._reminder_text = None
        # No camera (never saw anyone): we cannot tell, so speak. With a camera: only when someone is around.
        someone_here = self._seen_ts is None or now - self._seen_ts <= c.reminder_away_s
        if self.mode == "ok" and self._reminders_due and self._reminder_text is None and someone_here:
            r = self._reminders_due.pop(0)
            log.info("reminder: %s", r.text)
            self._reminder_text, self._reminder_until = r.text, now + c.reminder_s
            out += self._say(now, r.spoken(now), "happy")
            self._asked = ("reminder", r)  # "yes" / "done" or "not yet" (comes back later)
        return out + [self._ui(now)]

    # ---- earable: stress (T-05) ----
    def _features(self, f: EarableFeatures) -> list:
        c, now = self.cfg, f.ts
        valid = (f.hr_bpm is not None and f.quality >= c.min_quality
                 and (f.motion_level or 0.0) <= c.max_motion)
        if not valid:
            return []  # the earphone is out, or the person moves: ignore the vitals
        self._hr, self._hr_ts = f.hr_bpm, now
        if f.resp_rate_bpm is not None and 6 <= f.resp_rate_bpm <= 40:  # outside: not a breathing rhythm
            self._resp = (now, f.resp_rate_bpm)
        if self.baseline is None:
            self._base_samples.append((now, f.hr_bpm))
            if now - self._base_samples[0][0] >= c.baseline_s and len(self._base_samples) >= c.baseline_min_samples:
                self.baseline = statistics.median(h for _, h in self._base_samples)
                log.info("baseline heart rate: %.0f bpm", self.baseline)
            return []
        ratio = f.hr_bpm / self.baseline
        if self.mode in ("ok", "describe", "find"):  # stress takes over from the looking screens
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

    def expecting_reply(self, now: float) -> bool:
        """The station just spoke and waits for an answer (no wake word needed until then)."""
        return now <= self._listen_until

    # ---- speech: what the person said (hub/intent.py) ----
    def _heard(self, u: UserUtterance) -> list:
        """Act on speech only when it is for us: wake word, a reply right after we spoke, or an emergency."""
        now, i = u.ts, intent.parse(u.text)  # speech does not align the heading: people talk without facing us
        alert = self.mode in ("fall_alert", "calling")
        if not (i.addressed or i.emergency or alert or now <= self._listen_until):
            return []
        log.info("heard (%s): %s", i.kind, u.text)
        k = i.kind
        if k not in ("unknown", "find", "describe") or not self.expecting_reply(now):
            self._clear_dialogue()
        if k == "help":
            return [] if alert else self._ask_for_help(now)
        if k == "call" or (k == "yes" and self.mode == "fall_alert"):
            return self._act(UiAction(ts=now, action="call"))
        if k == "stop":
            return self._hush(now)
        if k in ("yes", "no", "okay") and self.mode == "ok" and self._asked is not None and now <= self._listen_until:
            return self._answered(now, yes=k != "no")
        if k == "no" and alert:
            return []  # "no" to "are you alright?" is not "I'm okay": the countdown carries on
        if k in ("no", "im_ok"):
            if self.mode != "ok":
                return self._act(UiAction(ts=now, action="im_ok"))
            return self._say(now, "Good. I'm glad to hear it.", "happy", listen=False) if k == "im_ok" else []
        if alert:
            return []  # during an alert only help, yes and "I'm okay" count
        if k == "thanks":
            if self.mode in ("describe", "find"):
                return self._act(UiAction(ts=now, action="im_ok"))
            return self._say(now, self._vary("thanks", THANKS_WORDS), "happy", listen=False)
        if k in ("describe", "find", "check_in", "relax"):
            if self.mode in ("describe", "find"):  # a new question replaces the open answer
                self._enter_quietly("ok", now)
            if self.mode != "ok":
                return self._say(now, "Let's finish this first. Tap I'm okay when you're ready.", "listening")
            out = self._act(UiAction(ts=now, action=k, target=i.target))
            if k in ("describe", "find"):
                self._recent_questions.append((now, i.text[:320]))
            return out
        if k == "wake":
            return self._say(now, self._vary("wake", WAKE_REPLIES), "listening")
        if k == "greeting":
            return self._say(now, f"{_greeting(now, self.cfg.person_name)}! How can I help?", "happy")
        if k in ("yes", "okay"):
            return []  # nothing was asked: a plain "okay" after an answer needs no reply
        if self.cfg.llm and self.mode in ("ok", "describe", "find") and i.text:
            kind = "vision" if self._needs_frame(i.text, now) else "chat"
            fallback = (
                "I can't confirm that from my camera right now."
                if kind == "vision"
                else SORRY
            )
            request = self._ask_llm(
                now, kind, i.text, fallback, "happy", self._chat_context(now)
            )
            self._recent_questions.append((now, i.text[:320]))
            return [request]
        return self._say(now, SORRY, "listening", listen=False)

    # ---- language model (hub/llm.py): asked, then the reply comes back as an LlmReply ----
    def _ask_llm(self, now: float, kind: str, text: str, fallback: str, expr: str, context: str = "") -> LlmRequest:
        self._llm_ref += 1
        self._llm_wait = {"ref": self._llm_ref, "kind": kind, "since": self._mode_since, "expr": expr}
        return LlmRequest(ts=now, ref=self._llm_ref, kind=kind, text=text, fallback=fallback, context=context)

    def _llm_reply(self, r: LlmReply) -> list:
        """Say the reply, unless the moment has passed: a newer question, "stop", or the mode changed meanwhile."""
        w = self._llm_wait
        if w is None or r.ref != w["ref"] or self._mode_since != w["since"]:
            return []
        self._llm_wait = None
        if w["kind"] == "describe":
            if self.mode != "describe":
                return []
            self._answer = r.text  # the screen shows the words that are spoken
        elif r.from_model:
            self._last_chat = (r.ts, w["kind"], r.text[:320])
        # the fallback "Sorry, I didn't catch that" asks nothing (same as the rules' own sorry)
        return self._say(r.ts, r.text, w["expr"], listen=r.from_model or w["kind"] != "chat")

    def _clear_dialogue(self) -> None:
        self._last_chat = None
        self._recent_questions.clear()

    def _needs_frame(self, text: str, now: float) -> bool:
        if not self.cfg.vision_llm:
            return False
        previous = self._last_chat
        return bool(
            _VISUAL_QUESTION.search(text)
            or (
                previous
                and previous[1] == "vision"
                and now - previous[0] <= 2 * self.cfg.listen_window_s
                and _VISUAL_FOLLOWUP.search(text)
            )
        )

    def _chat_context(self, now: float) -> str:
        t = time.localtime(now)
        parts = [f"It is {time.strftime('%A %-d %B, %H:%M', t)}."]
        max_age = 2 * self.cfg.listen_window_s
        recent = [
            text for ts, text in self._recent_questions if 0 <= now - ts <= max_age
        ]
        if recent:
            parts.append("Recent user requests, oldest first: " + " / ".join(recent))
        if self._last_chat is not None:
            ts, _, answer = self._last_chat
            if 0 <= now - ts <= max_age:
                parts.append(f'Jonathan last replied: "{answer}".')
        if self.cfg.person_name:
            parts.append(f"The person's name is {self.cfg.person_name}.")
        seen = sorted({friendly(x.label) for x in self.world.things(now) if self.world.visible(x, now)
                       and x.label != "person"})
        if seen:
            parts.append("The camera sees: " + ", ".join(seen) + ".")
        return " ".join(parts)

    def _button(self, now: float) -> list:
        """The earphone button: a hands-free "I'm okay" / "done" / "I'm listening" (no screen, no microphone needed)."""
        if self.mode == "calling":
            return []  # an accidental press must not cancel a call for help (the screen's I'm okay can)
        if self.mode != "ok":
            return self._act(UiAction(ts=now, action="im_ok"))  # fall alert, stress, breathing, an open answer
        if self._reminder_text is not None:
            self._asked = None
            return self._act(UiAction(ts=now, action="im_ok"))  # "Lovely, thank you."
        return self._say(now, self._vary("wake", WAKE_REPLIES), "listening")  # a reply needs no wake word now

    def _answered(self, now: float, yes: bool) -> list:
        """'Yes' / 'no' / 'okay' to the question the station just asked."""
        topic, item = self._asked
        self._asked = None
        if topic == "reminder":
            self._reminder_text = None
            if yes:
                return self._say(now, "Lovely, thank you.", "happy")
            self._snoozed.append((now + self.cfg.reminder_snooze_s, replace(item, clock=None)))  # no time said again
            return self._say(now, "Alright, I'll remind you again a little later.", "happy")
        if topic == "breathe" and yes:
            return self._act(UiAction(ts=now, action="relax"))
        return self._say(now, self._vary("close", CLOSE_WORDS), "happy")

    def _vary(self, key: str, options: tuple[str, ...]) -> str:
        """The next of a few ways to say the same thing, in turn (all of them are prebaked)."""
        i = self._turn.get(key, 0)
        self._turn[key] = i + 1
        return options[i % len(options)]

    def _hush(self, now: float) -> list:
        """'Stop' / 'be quiet': the speech stops at once. A looking screen or the breathing exercise ends with it
        (quietly); during a fall alert or a call it means "I'm okay", as before."""
        if self.mode in ("fall_alert", "calling"):
            return self._act(UiAction(ts=now, action="im_ok"))
        if self.mode in ("stress", "breathing"):
            self._relax_until = None
            self._cooldown_until = now + self.cfg.cooldown_s
        if self.mode in ("describe", "find", "stress", "breathing"):
            self._enter_quietly("ok", now)
        self._listen_until = 0.0  # the conversation is over: back to the wake word
        self._reply_wanted = False
        self._clear_dialogue()
        self._expr_until = 0.0
        self._llm_wait = None     # and a reworded answer still on its way is not said
        return [SpeakRequest(ts=now, text="", priority="urgent", interrupt=True), self._ui(now)]

    def speech_finished(self, now: float) -> None:
        """The speaker finished a sentence: the reply window starts now, not when the sentence was asked for
        (a long answer, or one that waited behind another, would otherwise use up the window while playing)."""
        if self._reply_wanted and self._listen_until:
            self._listen_until = max(self._listen_until, now + self.cfg.listen_window_s)

    def _ask_for_help(self, now: float) -> list:
        """'Help!' or 'I fell': the same safety flow as a fall. Without an answer it calls when the countdown ends."""
        self._deadline = now + self.cfg.fall_countdown_s
        self._last_prompt = now
        return self._enter("fall_alert", now, "I'm here. Shall I call for help? Say yes, or tap I'm okay.",
                           urgent=True)

    # ---- vision: presence and gaze ----
    def _presence(self, p: PresenceEvent) -> list:
        c, now = self.cfg, p.ts
        back = self._seen_ts is None or now - self._seen_ts >= c.greet_after_s
        if self._person is None or now - self._person[0] > 1.0:  # a new sighting: old depths are someone else's
            self._depths.clear()
        if p.distance_m is not None:
            self._depths.append(p.distance_m)
        # x is already smoothed on the camera; depth is not, and stereo depth on a person jumps now and then
        self._person = (now, p.x, statistics.median(self._depths) if self._depths else None)
        self._seen_ts, self._gaze = now, max(-1.0, min(1.0, -p.x))  # mirrored: the camera faces the person
        if back and self.mode == "ok":
            log.info("person arrived")
            return self._say(now, arrival_words(now, self.cfg.person_name), "happy", listen=False)
        if now - self._ui_ts >= 0.25:  # let the eyes follow, but not faster than 4 screen updates a second
            if self.mode in ("describe", "find") and now - self._live_map_ts >= 0.5:  # "you" moves on the map
                self._live_map_ts = now
                self._scene_ui = self._map(now)
                self._follow_pointer(now)
            return [self._ui(now)]
        return []

    def _follow_pointer(self, now: float) -> None:
        """Guided find: the arrow follows the person between the spoken hints (those stay on the 1 s tick)."""
        g = self._guide
        if self.mode != "find" or g is None or not self._pointer_ui or g["mem"].pos() is None:
            return
        pos = self._user_pos(now)
        if pos is None:
            return
        right, forward = self._relative(now, *pos, *g["mem"].pos())
        self._pointer_ui = {**self._pointer_ui, "right_m": round(right, 2), "forward_m": round(forward, 2),
                            "aligned": self.heading_aligned(now)}

    # ---- screen ----
    def _action(self, a: UiAction) -> list:
        self._align_heading(a.ts)  # a tap on the screen: the person faces the station right now
        return self._act(a)

    def _act(self, a: UiAction) -> list:
        """What a button (or the same request by voice, which does not align the heading) does."""
        now = a.ts
        if a.action == "im_ok" and self.mode != "ok":
            fell = self.mode in ("fall_alert", "calling")
            if fell:
                self._fall_ignore_until = now + self.cfg.fall_ignore_after_ok_s
                self._fall_seen.clear()
            # Also after a fall: the pulse is still up from the scare, and that is not a stress episode.
            # Closing a describe / find screen ("Thanks") is not an episode and must not block a stress alert.
            if self.mode not in ("describe", "find"):
                self._cooldown_until = now + self.cfg.cooldown_s
            self._deadline = None
            self._relax_until = None
            if fell:
                return self._enter("ok", now, "Oh, I'm so glad you're okay. I'll stay right here.", expr="happy")
            return self._enter("ok", now, self._vary("close", CLOSE_WORDS))
        if a.action == "call" and self.mode != "calling":
            self._deadline = None
            self._relax_until = None
            return self._enter("calling", now, "Of course. I'm calling for help now.", urgent=True) + [
                CallRequest(ts=now, reason="call button")]
        if a.action in ("describe", "find") and self.mode in ("describe", "find"):
            self._enter_quietly("ok", now)  # "Look again" / "Find something else": a new question replaces the answer
        if self.mode != "ok":
            return []  # the companion buttons only work when nothing else is going on
        if a.action == "im_ok" and self._reminder_text is not None:
            self._reminder_text = None
            return self._say(now, "Lovely, thank you.", "happy")
        if a.action == "check_in":
            self._reminder_text = None
            quick = self._hr_quick(now) or (self._breaths(now) or 0) > 20
            out = self._say(now, self._check_in_text(now) + (" Shall we breathe together?" if quick else ""),
                            "listening")
            self._asked = ("breathe", None) if quick else None
            return out
        if a.action == "relax":
            self._relax_until = now + self.cfg.relax_s
            self._cooldown_until = now + self.cfg.relax_s + self.cfg.cooldown_s
            return self._enter("breathing", now, "Let's breathe together. In slowly through your nose, "
                                                 "and gently out.")
        if a.action == "describe":
            return self._describe(now)
        if a.action == "find":
            return self._find(now, a.target)
        return []

    # ---- vision: what do I see, where is it (T-19) ----
    def _remember(self, snap: SceneSnapshot) -> list:
        """Update the digital twin of the room. While the map is open it follows every change live."""
        self._scene = snap
        events = self.world.update(snap)
        if self.mode not in ("describe", "find"):
            return []
        now = snap.ts
        self._scene_ui = self._map(now)
        if self.mode == "find":  # the find map follows the room; "has moved" is only said on the describe map
            return [self._ui(now)]
        out: list = []
        moved = [e.track for e in events if e.kind == "moved"]
        if moved and now - self._moved_said >= self.cfg.moved_say_every_s:
            self._moved_said = now
            names = sorted({friendly(t.label) for t in moved})
            what = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
            out.append(SpeakRequest(ts=now, text=f"The {what} {'has' if len(names) == 1 else 'have'} moved."))
        return out + [self._ui(now)]

    def _me(self, now: float) -> Optional[Track]:
        """The person in view who is asking: the most recently seen, then the nearest. A person walking fast can leave
        a stale track behind for a few seconds; the fresh one wins, so that ghost is never 'you'."""
        people = [t for t in self.world.things(now, include_people=True)
                  if t.label == "person" and self.world.visible(t, now)]
        if not people:
            return None
        return min(people, key=lambda t: (-round(t.ts, 1), t.distance_m if t.distance_m is not None else math.inf))

    def _user_pos(self, now: float) -> Optional[tuple[float, float]]:
        """Where the person asking stands (sideways m, depth m, camera frame): the 10 Hz camera presence with its
        depth median while fresh, else their 1 Hz room-model track. None when nobody is located."""
        p = self._person
        if p is not None and p[2] is not None and now - p[0] <= self.cfg.guide_person_fresh_s:
            return self._person_pos()
        me = self._me(now)
        return me.pos() if me is not None else None

    def _map(self, now: float, target_id: Optional[int] = None) -> list[dict]:
        me, pos = self._me(now), self._user_pos(now)
        target = target_id if target_id is not None else self._find_id if self.mode == "find" else None
        items = self.world.map_items(now, you_id=me.id if me else None, limit=self.cfg.scene_max_objects,
                                     target_id=target)
        if pos is not None:
            if not (items and items[0].get("you")):  # located by the camera before the room model caught up
                items.insert(0, {"id": 0, "label": "you", "you": True, "visible": True, "age_s": 0.0, "moved": False})
            you = items[0]
            # the same position find and describe use (mirrored: the map is drawn as seen facing the station)
            you["x"] = round(-self.world.image_x_of(*pos), 2)
            you["distance_m"] = round(pos[1], 2)
            you["lat_m"], you["dep_m"] = round(-pos[0], 2), round(pos[1], 2)
            # which way they face, for the arrow on "You": screen degrees, 0 = up (away from the station), clockwise
            you["facing_deg"] = round(-math.degrees(self.facing(now, *pos)))
            you["aligned"] = self.heading_aligned(now)
        return items

    def _from_person(self, pos: Optional[tuple[float, float]], t: Track, now: float) -> Optional[tuple[float, float]]:
        """(right_m, forward_m) of a thing as the PERSON sees it (the camera is on the station, not on the person):
        from where they stand, facing the way the earphone says (or the station). None if a position is unknown."""
        if pos is None or t.pos() is None:
            return None
        return self._relative(now, *pos, *t.pos())

    def _where_words(self, t: Track, pos: Optional[tuple[float, float]], now: float) -> str:
        rel = self._from_person(pos, t, now)
        if rel is not None:
            on = f" on the {friendly(t.near)}," if t.near and _rel(t) == "on" else ""  # "a cup on the table, ahead"
            return f"{_with_article(friendly(t.label))}{on} {guide.around_words(*rel, self.cfg.step_m)}"
        on = f" on the {friendly(t.near)}," if t.near and _rel(t) == "on" else ""
        part = f"{_with_article(friendly(t.label))}{on} {direction_words(-self.world.image_x(t))}"
        dist = distance_words(t.distance_m)
        if dist:
            part += f" {dist}" if dist.startswith("within") else f" {dist} away"
        return part

    def _describe(self, now: float) -> list:
        snap = self._scene
        if snap is None or now - snap.ts > self.cfg.scene_fresh_s:
            return self._say(now, "I'm sorry, my eyes aren't ready yet. Ask me again a little later.", "listening")
        me, pos = self._me(now), self._user_pos(now)
        located = pos is not None
        things = [t for t in self.world.things(now, include_people=True) if t is not me]
        if located:  # nearest to the person first, not nearest to the station
            things.sort(key=lambda t: math.hypot(*self._from_person(pos, t, now)) if t.pos() else math.inf)
        # in view: seen within the last few seconds (one missed frame does not hide a cup), like the map; people only
        # in the latest frame, since they move and an old track of the person asking could be described to them
        in_view = [t for t in things if (t.ts == snap.ts if t.label == "person" else self.world.visible(t, now))]
        remembered = [t for t in things if t not in in_view and t.label != "person" and now - t.ts <= self.cfg.remember_s]
        if in_view:
            parts = [self._where_words(t, pos, now) for t in in_view[:self.cfg.scene_say_max]]
            text = "I can see " + (parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + ", and " + parts[-1]) + "."
            if not located:  # the directions are from the station's side then: say so
                text = "I can't see where you are, so imagine standing in front of me. " + text
        else:
            text = "I can't see anything I recognise right now."
        if remembered:  # the twin remembers what is hidden or out of view
            r = sorted(remembered, key=lambda t: -t.ts)[:2]
            words = [f"{_with_article(friendly(t.label))}" + (f" {_rel(t)} the {friendly(t.near)}" if t.near else "")
                     for t in r]
            text += " Out of sight, I remember " + " and ".join(words) + "."
        if self.cfg.vision_llm and not in_view:
            return [
                self._ask_llm(
                    now,
                    "vision",
                    "What can you see around me?",
                    text,
                    "listening",
                    self._chat_context(now),
                )
            ]
        if self.cfg.llm and in_view:  # a prebaked lead-in now; the reworded answer follows (or the template, if slow)
            out = self._enter("describe", now, LOOK_LEAD_IN, expr="listening", answer=text, scene=self._map(now))
            return out + [self._ask_llm(now, "describe", text, text, "listening")]
        return self._enter("describe", now, text, expr="listening", answer=text, scene=self._map(now))

    def _find(self, now: float, target: Optional[str]) -> list:
        label = (target or "").strip().lower()
        label = ALIASES.get(label, label)
        if not label:
            return self._say(now, "What would you like me to find?", "listening")
        if label == "person":
            return self._say(now, "I can't look for people yet, but I can tell you what I see.", "listening")
        name = friendly(label)
        mem = self.world.best(label)
        self._find_id = mem.id if mem is not None else None
        if mem is None:
            if label not in COCO:
                text = f"I'm sorry, I can't recognise your {name} yet. I can look for things like a phone, a cup or a remote."
            else:
                text = (
                    f"I haven't seen your {name} yet. If you hold it up in front of me, "
                    "I'll remember where it is."
                )
            if self.cfg.vision_llm:
                question = (
                    f"Can you see my {name}? Where is it relative to something visible?"
                )
                return [
                    self._ask_llm(
                        now,
                        "vision",
                        question,
                        text,
                        "listening",
                        self._chat_context(now),
                    )
                ]
            if label not in COCO:
                return self._say(now, text, "listening")
            return self._enter("find", now, text, expr="listening", answer=text, pointer=None)
        vx, age = -self.world.image_x(mem), max(0.0, now - mem.ts)
        rel = self._person_relative(now, mem)
        if rel is not None:
            right, forward = rel
            text = self._guided_text(now, name, right, forward, age)
            pointer = {"label": label, "x": round(vx, 2), "distance_m": mem.distance_m, "age_s": round(age, 1),
                       "right_m": round(right, 2), "forward_m": round(forward, 2), "guiding": True,
                       "aligned": self.heading_aligned(now), "id": mem.id}
            out = self._enter("find", now, text, expr="happy", answer=text, pointer=pointer,
                              scene=self._map(now, target_id=mem.id))
            if guide.total_m(right, forward) >= self.cfg.guide_near_m:  # next to it already: nothing to guide
                self._guide = {"label": label, "name": name, "mem": mem, "say_ts": now, "total": guide.total_m(right, forward),
                               "pos": self._person_pos()}
            else:
                pointer["guiding"] = False
            return out
        where = "straight ahead of me" if abs(vx) <= 0.12 else direction_words(vx)
        text = f"Your {name} is {where}"
        if mem.near:
            text += f", {_rel(mem)} the {friendly(mem.near)}"
        dist = distance_words(mem.distance_m)
        if dist == "within arm's reach":
            text += ", within arm's reach of me"
        elif dist:
            text += f", {dist} from me"
        text += f". I saw it {age_words(age)}."
        pointer = {"label": label, "x": round(vx, 2), "distance_m": mem.distance_m, "age_s": round(age, 1),
                   "right_m": None, "forward_m": None, "guiding": False, "id": mem.id}
        return self._enter("find", now, text, expr="happy", answer=text, pointer=pointer,
                           scene=self._map(now, target_id=mem.id))

    # ---- where the person faces: the camera locates them, the earphone says how far they turned ----
    def _align_heading(self, now: float) -> None:
        """The person faces the station right now (tapped it, spoke to it): remember which earphone yaw that is."""
        h, pos = self._head, self._user_pos(now)
        if h is None or now - h[0] > 2.0 or pos is None:
            return
        pl, pd = pos
        self._anchor = (math.atan2(-pl, -pd), h[1], now)
        log.info("head direction aligned to the room (yaw %.0f deg)", h[1])

    def heading_aligned(self, now: float) -> bool:
        """True while the facing direction comes from the earphone (aligned recently, fresh head data)."""
        a, h = self._anchor, self._head
        return bool(a and h and now - a[2] <= self.cfg.heading_anchor_s and now - h[0] <= 2.0)

    def facing(self, now: float, pl: float, pd: float) -> float:
        """Facing angle in the camera's top view (0 = away from the station, clockwise). Without an aligned earphone
        heading: towards the station, which is how people stand when they talk to it."""
        a, h = self._anchor, self._head
        if self.heading_aligned(now):
            return a[0] - math.radians(h[1] - a[1])  # yaw + = turned left = counter-clockwise from above
        return math.atan2(-pl, -pd)

    def _relative(self, now: float, pl: float, pd: float, ol: float, od: float) -> tuple[float, float]:
        """(right_m, forward_m) of a point as the person sees it, from where they stand and the way they face."""
        phi = self.facing(now, pl, pd)
        vx, vy = ol - pl, od - pd
        return vx * math.cos(phi) - vy * math.sin(phi), vx * math.sin(phi) + vy * math.cos(phi)

    # ---- guided find: tell the person where to go from where THEY stand ----
    def _person_relative(self, now: float, mem: Track) -> Optional[tuple[float, float]]:
        """(right_m, forward_m) from the person to the remembered object; None without a fresh person with depth."""
        p = self._person
        if p is None or p[2] is None or mem.pos() is None or now - p[0] > self.cfg.guide_person_fresh_s:
            return None
        return self._relative(now, *self._person_pos(), *mem.pos())

    def _person_pos(self) -> tuple[float, float]:
        _, x, d = self._person  # type: ignore[misc]
        return guide.lateral_m(x, d, self.cfg.hfov_deg), d

    def _guided_text(self, now: float, name: str, right: float, forward: float, age: float) -> str:
        if guide.total_m(right, forward) < self.cfg.guide_near_m:
            text = f"Your {name} is right next to you, you should be able to reach it."
        else:
            text = f"Your {name} is {self._steps(now, right, forward)}."
        if age >= 20:
            text += f" I last saw it {age_words(age)}."
        return text

    def _steps(self, now: float, right: float, forward: float) -> str:
        """Step directions; 'towards me' only while the person is taken to face the station."""
        return guide.steps_words(right, forward, self.cfg.step_m, facing_station=not self.heading_aligned(now))

    def _guide_tick(self, now: float) -> list:
        g, c = self._guide, self.cfg
        p = self._person
        if p is None or p[2] is None or now - p[0] > c.guide_person_fresh_s:
            if p is None or now - p[0] > c.guide_every_s * 2:  # the person left the view: stop guiding
                self._guide = None
                if self._pointer_ui:
                    self._pointer_ui = {**self._pointer_ui, "right_m": None, "forward_m": None, "guiding": False}
            return []
        if g["mem"].pos() is None:
            return []
        right, forward = self._relative(now, *self._person_pos(), *g["mem"].pos())
        total = guide.total_m(right, forward)
        if self._pointer_ui:
            self._pointer_ui = {**self._pointer_ui, "right_m": round(right, 2), "forward_m": round(forward, 2),
                                "guiding": total >= c.guide_near_m, "aligned": self.heading_aligned(now)}
        if total < c.guide_near_m:
            self._guide = None
            self._mode_since = now  # keep the happy ending on screen for a while
            self._pointer_ui = {**self._pointer_ui, "guiding": False} if self._pointer_ui else None
            self._answer = "You're right next to it now. Well done!"
            return self._say(now, self._answer, "happy")
        if now - g["say_ts"] < c.guide_every_s:
            return []
        lat, d = self._person_pos()
        if math.hypot(lat - g["pos"][0], d - g["pos"][1]) < c.guide_moved_m:
            return []
        if total > g["total"] + 0.15:
            text, expr = f"Let me help again. It's {self._steps(now, right, forward)}.", "listening"
        elif total < 1.2:
            text, expr = "You're getting close.", "happy"
        else:
            text, expr = guide.nudge_words(right, forward, not self.heading_aligned(now)) + ".", "listening"
        g.update(say_ts=now, total=total, pos=(lat, d))
        self._answer = text
        return self._say(now, text, expr)

    def _check_in_text(self, now: float) -> str:
        if not self._hr_fresh(now):
            return "I'm here with you. I can't feel your heartbeat right now. Is the earphone in?"
        how = "a little quick" if self._hr_quick(now) else "nice and steady"
        text = f"I'm here with you. Your heart is {how}, at {round(self._hr)} beats a minute"
        r = self._breaths(now)
        if r is not None:
            calm = "a little fast" if r > 20 else "slow and calm" if r < 12 else "calm"
            text += f", and your breathing is {calm}"  # no number: the in-ear estimate is rough (T-33)
        return text + "."

    def _breaths(self, now: float) -> Optional[float]:
        """Breaths a minute from the earphone, if measured recently (it needs 30 s of rest)."""
        if self._resp is None or now - self._resp[0] > self.cfg.resp_stale_s:
            return None
        return self._resp[1]

    def _hr_quick(self, now: float) -> bool:
        return self._hr_fresh(now) and self.baseline is not None and self._hr / self.baseline >= self.cfg.stress_ratio

    # ---- helpers ----
    def _enter_quietly(self, mode: str, now: float) -> None:
        """Change the mode without speaking (a looking screen runs out); the next tick shows it."""
        log.info("mode %s -> %s", self.mode, mode)
        self.mode, self._mode_since = mode, now
        if mode in ("breathing", "stress", "fall_alert", "calling"):
            self._clear_dialogue()
        self._answer = self._scene_ui = self._pointer_ui = None
        self._guide = None

    def _enter(self, mode: str, now: float, say: str, urgent: bool = False, expr: Optional[str] = None,
               answer: Optional[str] = None, scene: Optional[list] = None, pointer: Optional[dict] = None) -> list:
        log.info("mode %s -> %s", self.mode, mode)
        if self._reminder_text is not None and self._asked is not None and self._asked[0] == "reminder":
            # cut off before the person answered (a fall, stress, a new question): it comes back later
            self._snoozed.append((now + self.cfg.reminder_snooze_s, replace(self._asked[1], clock=None)))
        self.mode, self._mode_since = mode, now
        if mode in ("breathing", "stress", "fall_alert", "calling"):
            self._clear_dialogue()
        self._answer, self._scene_ui, self._pointer_ui = answer, scene, pointer
        self._guide = None
        self._reminder_text = None  # a reminder is only shown in mode ok
        self._above_since = self._below_since = None
        self._expr_until = 0.0
        if mode != "breathing":
            self._relax_until = None
        self._listen_until = now + self.cfg.listen_window_s
        self._reply_wanted = True
        self._asked = None
        if expr:
            return self._say(now, say, expr, urgent)
        return [SpeakRequest(ts=now, text=say, priority="urgent" if urgent else "normal", interrupt=urgent),
                self._ui(now)]

    def _say(self, now: float, text: str, expr: str, urgent: bool = False, listen: bool = True) -> list:
        """Speak without changing the mode; the face shows `expr` for a few seconds. `listen=False` for a sentence that
        asks nothing (a greeting, "you're welcome", "sorry I didn't catch that"): it must not open the reply window,
        or the next bit of room talk is taken for an answer and gets a reply of its own."""
        self._expr, self._expr_until = expr, now + self.cfg.expression_s
        self._reply_wanted = listen
        if listen:
            self._listen_until = now + self.cfg.listen_window_s  # the person may answer without the wake word
        self._asked = None  # a new sentence replaces the open question (the caller sets a new one)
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
        looking = self.mode in ("describe", "find") and self._answer
        reminding = self.mode == "ok" and self._reminder_text is not None and now < self._reminder_until
        message = self._answer if looking else self._reminder_text if reminding else MESSAGES[self.mode]
        return UiState(ts=now, mode=self.mode, message=message,
                       hr_bpm=round(self._hr) if self._hr_fresh(now) else None, countdown_s=countdown,
                       expression=expr, gaze_x=round(self._gaze, 2) if seen else None,
                       scene=self._scene_ui if self.mode in ("describe", "find") else None,
                       pointer=self._pointer_ui if self.mode == "find" else None)


def _rel(t: Track) -> str:
    """'on' (the cup is on the table) or 'near' (next to it)."""
    return "on" if getattr(t, "on", False) else "near"


def _greeting(ts: float, name: str = "") -> str:
    hour = time.localtime(ts).tm_hour
    if 5 <= hour < 12:
        g = "Good morning"
    elif 12 <= hour < 18:
        g = "Good afternoon"
    else:
        g = "Good evening" if 18 <= hour < 23 else "Hello"
    return f"{g}, {name}" if name else g


def arrival_words(ts: float, name: str = "") -> str:
    """What the station says when the person comes back into view."""
    return f"{_greeting(ts, name)}! It's lovely to see you."
