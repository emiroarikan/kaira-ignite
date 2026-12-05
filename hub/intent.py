"""What did the person say? Spoken text (from voice/stt.py) -> one Intent. Pure, no I/O, deterministic rules.

The station listens all the time, so most speech in the room is not for it. The brain only acts when:
- the wake word was said ("Kaira, where is my phone?"; Whisper's spellings of it are accepted), or
- the station just spoke or asked something (a short conversation window, see Brain), or
- it is an emergency ("help", "I fell", "I can't get up"): those always count.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

# How Whisper tends to write "Kaira"
WAKE_WORDS = ("kaira", "kayra", "kaera", "keira", "kira", "kyra", "kiera", "cara", "kara", "kyrah", "kairah")

_NOT_OK = r"\b(i'?m|i am) not (okay|ok|fine|alright|all right|good)\b"
_NO_HELP = r"\b(don'?t|do not|no) need (any )?help\b|\bno help\b(?! me\b)"  # "no, help me!" is a call for help
_CALL = r"\b(call|phone|ring) (for help|someone|somebody|an ambulance|the ambulance|my \w+|help)\b|\bemergency\b|\bambulance\b"
_HELP = r"\bhelp\b(?! (am|is|are|do|does|did|can|could|will|would|should) (i|my|the|it|that|you)\b)|\bi('?ve| have)? fall(en)?\b|\bi fell\b|\bi can'?t get up\b|\bi'?m hurt\b|\bit hurts\b|\bi'?m in pain\b"
_OK = (r"\b(i'?m|i am|i feel) (okay|ok|fine|alright|all right|good|better)\b|\bcancel\b|\bnever ?mind\b"
       r"|\ball good\b|\bno thanks\b")
# "Stop" means "stop talking" (the speech stops at once), not "I'm okay"
_STOP = (r"^(please )?(stop|shush|hush|quiet|silence)\b|\b(stop (it|talking|speaking|now|please)|be quiet|quiet please"
         r"|shut up|that'?s enough|enough now|okay stop|ok stop)\b")
_YES = r"^(yes|yeah|yep|please|yes please|do it|go ahead)\b"
_NO_OKAY = r"^(no|nope)\b.*\b(i'?m|i am) (okay|ok|fine|alright|all right|good)\b"  # "no, I'm fine": okay wins over "no"
_NO = r"^(no|nope|no no|not now|not yet|later|maybe later|in a minute)\b"
# A bare "okay" / "done" / "sure": agreement when the station asked something, otherwise a plain acknowledgement
_AGREE = r"^(ok|okay|alright|all right|sure|fine|done|got it|i did|i have|i've done it|already|of course)$"
_DESCRIBE = (r"\b(what'?s?|less|lots) (is )?(around|in front|near|here|there)\b|\bwhat (do|can) you see\b|\bdescribe\b"
             r"|\blook around\b|\bwhat'?s around me\b|\bwhere am i\b")
_FIND = r"\b(where('?s| is| are| did i put| did i leave)|find|look for|have you seen|did you see|i can'?t find|i lost)\s+(?P<obj>.+)"
_CHECK_IN = r"\b(how|help|hell|cup|hal) am i\b|\bhow'?s my (heart|pulse)\b|\bmy (heart|pulse|heart rate)\b|\bheart ?rate\b|\bcheck on me\b"
_RELAX = r"\bbreathe?\b|\bbreathing\b|\brelax\b|\bcalm (me )?down\b|\bi'?m (so )?(stressed|anxious|nervous|worried)\b"
_THANKS = r"\bthank(s| you)\b"
_GREETING = r"^(hi|hello|hey|good (morning|afternoon|evening))\b"

_DROP_OBJ = r"\b(please|for me|now|again|today|right now|you)\b"
_ARTICLES = r"^(my|the|a|an|our|his|her)\s+"


@dataclass
class Intent:
    kind: str                  # help | call | im_ok | stop | yes | no | okay | describe | find | check_in | relax | thanks |
                               # greeting | wake (only the wake word) | unknown
    target: Optional[str] = None   # find: what to look for, as said ("phone", "glasses"); the brain maps it
    addressed: bool = False        # the wake word was said
    text: str = ""                 # the cleaned text without the wake word

    @property
    def emergency(self) -> bool:
        return self.kind in ("help", "call")


def normalise(text: str) -> str:
    t = text.lower().replace("’", "'").replace("‘", "'")
    t = re.sub(r"[^a-z0-9' ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def strip_wake(t: str) -> tuple[str, bool]:
    """Remove the wake word (and a 'hey'/'ok' before it); return (rest, was it there)."""
    words = t.split()
    for i, w in enumerate(words):
        if w.strip("'s") in WAKE_WORDS:
            rest = words[:max(0, i - 1)] if i and words[i - 1] in ("hey", "ok", "okay", "hi", "hello") else words[:i]
            return " ".join(rest + words[i + 1:]).strip(), True
    return t, False


def _target(raw: str) -> Optional[str]:
    t = re.sub(_DROP_OBJ, " ", raw)
    t = re.sub(r"\b(is|are|it|they|gone|go|went|put|left)\b.*$", "", t).strip()  # "my keys are gone" -> "my keys"
    t = re.sub(_ARTICLES, "", t).strip()
    t = re.sub(r"\s+", " ", t)
    return t or None


def parse(text: str) -> Intent:
    t, addressed = strip_wake(normalise(text))
    def it(kind: str, target: Optional[str] = None) -> Intent:
        return Intent(kind, target, addressed, t)
    if not t:
        return it("wake" if addressed else "unknown")
    if re.search(_NOT_OK, t):
        return it("help")
    if re.search(_NO_HELP, t):
        return it("im_ok")
    if re.search(_CALL, t):
        return it("call")
    if re.search(_HELP, t):
        return it("help")
    if re.search(_STOP, t):
        return it("stop")
    if re.search(_YES, t):
        return it("yes")
    if re.search(_NO_OKAY, t):
        return it("im_ok")
    if re.search(_NO, t):
        return it("no")
    if re.search(_OK, t):
        return it("im_ok")
    m = re.search(_FIND, t)
    if m and not re.search(_DESCRIBE, t):
        target = _target(m.group("obj"))
        if target and target not in ("i", "am i", "me", "you"):
            return it("find", target)
    if re.search(_DESCRIBE, t):
        return it("describe")
    if re.search(_CHECK_IN, t):
        return it("check_in")
    if re.search(_RELAX, t):
        return it("relax")
    if re.search(_THANKS, t):
        return it("thanks")
    if re.search(_GREETING, t):
        return it("greeting")
    if re.search(_AGREE, t):
        return it("okay")
    return it("unknown")
