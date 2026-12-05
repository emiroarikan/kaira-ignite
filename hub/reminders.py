"""Gentle reminders (water, tablets, a call to family). No I/O except `from_file`, no clock of its own.

`REMINDERS_FILE` (default `config/reminders.json`) is a list of {"time": "09:00" | "every 2h" | "every 30m",
"text": "..."}. A clock time fires once a day, an interval fires every so often after the hub started.
`due(now)` returns each reminder once per occurrence; the brain decides when it is a good moment to speak.
"""
from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

log = logging.getLogger(__name__)

DEFAULT_FILE = "config/reminders.json"
_CLOCK = re.compile(r"^(\d{1,2}):(\d{2})$")
_EVERY = re.compile(r"^every\s+(\d+)\s*(h|hr|hrs|hour|hours|m|min|mins|minute|minutes)$", re.I)
_HOURS = ["twelve", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven"]


@dataclass
class Reminder:
    text: str
    clock: Optional[tuple[int, int]] = None   # (hour, minute), once a day
    every_s: Optional[float] = None           # or every so many seconds

    def spoken(self, now: Optional[float] = None) -> str:
        """'It's nine o'clock. Time for your morning tablets.' Interval reminders have no time prefix.
        The time said is the real one when `now` is given (a held or demo-triggered reminder is not on the dot)."""
        if self.clock is None:
            return self.text
        h, m = self.clock if now is None else (lambda t: (t.hour, t.minute))(datetime.fromtimestamp(now))
        return f"It's {clock_words(h, m)}. {self.text}"


def clock_words(hour: int, minute: int) -> str:
    h = _HOURS[hour % 12]
    if minute == 0:
        return f"{h} o'clock"
    if minute == 15:
        return f"quarter past {h}"
    if minute == 30:
        return f"half past {h}"
    if minute == 45:
        return f"quarter to {_HOURS[(hour + 1) % 12]}"
    if minute < 10:
        return f"{h} oh {_ONES[minute]}"
    return f"{h} {_minute_words(minute)}"


_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
         "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_TENS = {2: "twenty", 3: "thirty", 4: "forty", 5: "fifty"}


def _minute_words(m: int) -> str:
    """10..59 as words: 'twelve', 'fifty-six' (a text-to-speech voice reads '56' oddly after 'four')."""
    if m < 20:
        return _ONES[m]
    tens, ones = divmod(m, 10)
    return _TENS[tens] + (f"-{_ONES[ones]}" if ones else "")


def parse(item: dict) -> Reminder:
    text, when = str(item["text"]).strip(), str(item["time"]).strip()
    m = _CLOCK.match(when)
    if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
        return Reminder(text, clock=(int(m.group(1)), int(m.group(2))))
    m = _EVERY.match(when)
    if m and int(m.group(1)) > 0:
        unit = 3600 if m.group(2).lower().startswith("h") else 60
        return Reminder(text, every_s=int(m.group(1)) * unit)
    raise ValueError(f"bad reminder time {when!r}")


class ReminderSchedule:
    def __init__(self, reminders: list[Reminder]) -> None:
        self.reminders = reminders
        self._last: Optional[float] = None       # the previous `now`: a clock time fires when it lies in (last, now]
        self._next: dict[int, float] = {}        # interval reminders: when they fire next
        self._forced: list[Reminder] = []
        self._rotation = 0

    @classmethod
    def from_file(cls, path: Optional[str] = None) -> "ReminderSchedule":
        path = path or os.environ.get("REMINDERS_FILE") or DEFAULT_FILE
        items: list[Reminder] = []
        try:
            with open(path, encoding="utf-8") as f:
                raw = json.load(f)
            for item in raw:
                try:
                    items.append(parse(item))
                except (KeyError, TypeError, ValueError) as e:
                    log.warning("reminders: skipping %r (%s)", item, e)
        except FileNotFoundError:
            log.info("reminders: no file at %s, none set", path)
        except (OSError, ValueError, TypeError) as e:
            log.warning("reminders: cannot read %s (%s)", path, e)
        log.info("reminders: %d loaded", len(items))
        return cls(items)

    def trigger_next(self) -> Optional[Reminder]:
        """Debug and demo: make the next reminder (in turn) due on the next `due()` call."""
        if not self.reminders:
            return None
        r = self.reminders[self._rotation % len(self.reminders)]
        self._rotation += 1
        self._forced.append(r)
        return r

    def due(self, now: float) -> list[Reminder]:
        out, self._forced = self._forced, []
        last = now if self._last is None else self._last
        self._last = now
        for i, r in enumerate(self.reminders):
            if r.every_s is not None:
                nxt = self._next.setdefault(i, now + r.every_s)
                if now >= nxt:
                    out.append(r)
                    self._next[i] = nxt + r.every_s * (int((now - nxt) // r.every_s) + 1)  # skip missed ones
            elif r.clock is not None and now > last:
                day = datetime.fromtimestamp(now).replace(hour=r.clock[0], minute=r.clock[1], second=0, microsecond=0)
                for t in (day - timedelta(days=1), day):  # yesterday's too: a tick may straddle midnight
                    if last < t.timestamp() <= now:
                        out.append(r)
                        break
        return out
