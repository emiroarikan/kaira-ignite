"""Guided find (T-19 follow-up): where is the object from where the PERSON stands. Pure functions, no I/O.

The camera sees both the person and the object. The person faces the station (the camera), so their right is
the image's left: right = -(lateral_obj - lateral_person), and "towards me" (the station) = person_d - obj_d.
"""
from __future__ import annotations

import math

HFOV_DEG = 69.0   # OAK-D Lite colour camera, horizontal field of view
STEP_M = 0.6      # one small step
NEAR_M = 0.5      # closer than this: within reach
_NUMBERS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]


def lateral_m(x: float, d: float, hfov_deg: float = HFOV_DEG) -> float:
    """Sideways position in the camera frame (metres, positive = image right) from image x (-1..1) and depth."""
    return x * d * math.tan(math.radians(hfov_deg) / 2)


def relative_to_person(person_x: float, person_d: float, obj_x: float, obj_d: float,
                       hfov_deg: float = HFOV_DEG) -> tuple[float, float]:
    """(right_m, forward_m) of the object as the person sees it. forward_m > 0: towards the station."""
    right = -(lateral_m(obj_x, obj_d, hfov_deg) - lateral_m(person_x, person_d, hfov_deg))
    return right, person_d - obj_d


def _n(n: int) -> str:
    return _NUMBERS[n] if n < len(_NUMBERS) else str(n)


def steps_words(right_m: float, forward_m: float, step_m: float = STEP_M) -> str:
    """'about two small steps to your right and one step towards me', 'just to your left', 'right in front of you'."""
    ls, fs = round(abs(right_m) / step_m), round(abs(forward_m) / step_m)
    side = "right" if right_m >= 0 else "left"
    if ls == 0 and fs == 0:  # between 0.5 m and about one step
        if abs(right_m) >= abs(forward_m):
            return f"just to your {side}"
        return "right in front of you" if forward_m > 0 else "just behind you"
    if fs == 0 and ls == 1:
        return f"just to your {side}"
    if ls == 0 and fs == 1 and forward_m > 0:
        return "right in front of you"
    parts = []
    if ls:
        parts.append(f"{_n(ls)} small step{'s' if ls > 1 else ''} to your {side}")
    if fs:
        parts.append(f"{_n(fs)} step{'s' if fs > 1 else ''} " + ("towards me" if forward_m > 0 else "back, away from me"))
    return "about " + " and ".join(parts)


def total_m(right_m: float, forward_m: float) -> float:
    return math.hypot(right_m, forward_m)


def nudge_words(right_m: float, forward_m: float) -> str:
    """A short hint for the biggest remaining component: 'A little more to your right'."""
    if abs(right_m) >= abs(forward_m):
        return f"A little more to your {'right' if right_m >= 0 else 'left'}"
    return "A little further towards me" if forward_m > 0 else "A little back, away from me"
