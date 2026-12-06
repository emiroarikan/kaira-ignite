"""What did the person say? Spoken text (from voice/stt.py) -> one Intent. Pure, no I/O, deterministic rules.

The station listens all the time, so most speech in the room is not for it. The brain only acts when:
- the wake word was said ("Jonathan, where is my phone?"; the usual spellings of it are accepted), or
- the station just spoke or asked something (a short conversation window, see Brain), or
- it is an emergency ("help", "I fell", "I can't get up"): those always count.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

# The companion is called Jonathan (renamed from Kaira on 6 Dec 2026), and how speech to text tends to write it.
# The old name and its spellings still count, so a slip during the demo is not ignored.
WAKE_WORDS = ("jonathan", "johnathan", "jonathon", "johnathon", "jonatan", "jonothan", "jonathen", "jonathin",
              "kaira", "kayra", "kaera", "keira", "kira", "kyra", "kiera", "cara", "kara", "kyrah", "kairah")

_NOT_OK = r"\b(i'?m|i am) not (okay|ok|fine|alright|all right|good)\b"
_NO_HELP = r"\b(don'?t|do not|no) need (any )?help\b|\bno help\b(?! me\b)"  # "no, help me!" is a call for help
_CALL = r"\b(call|phone|ring) (for help|someone|somebody|an ambulance|the ambulance|my \w+|help)\b|\bemergency\b|\bambulance\b"
_HELP = (r"\bhelp\b(?! (am|is|are|do|does|did|can|could|will|would|should) (i|my|the|it|that|you)\b)"
         r"(?! (me )?(to )?(find|look|locate|search|see|read|breathe?|relax|calm|remember|check)\b)"
         r"|\bi (can'?t|cannot|could'?t|couldn'?t) breathe\b|\b(trouble|difficulty|hard to|struggling to) breath(e|ing)\b"
         r"|\bchest (pain|hurts|is hurting|feels tight)\b|\bheart attack\b|\bi'?m (so )?(dizzy|faint)\b|\bi feel (dizzy|faint)\b|\bi('?ve| have)? fall(en)?\b|\bi fell\b|\bi can'?t get up\b|\bi'?m hurt\b|\bit hurts\b|\bi'?m in pain\b")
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
_DESCRIBE = (r"\b(what'?s?|less|lots)( is| are)? (around|in front|near|nearby|close|here|there)\b"
             r"|\b(what('?s| is| are)?|which) (the )?(things|objects|items|stuff|else)( are| is)? (around|nearby|near|here|there|close)\b"
             r"|\b(what'?s?|which)( things| objects| items)?( is| are)? (in|inside) (the|this|my|our) (room|house|home|kitchen|area|space)\b"
             r"|\bwhat( things| objects| items)? (do|can|are) you (see|seeing|spot|notice|find)\b|\bwhat do i have (around|near|nearby)\b"
             r"|\bwhat('?s| is) (going on|happening) (around|here|near)\b|\bwhat('?s| is) (on|under) the (table|desk|floor|counter)\b"
             r"|\b(anything|something|anyone|anybody) (is )?(around|nearby|near|here|there|close)\b"
             r"|\b(look|have a look|take a look|looking) (around|about)\b|\bdescribe\b|\bwhat'?s around me\b|\bwhere am i\b")
_FIND = (r"\b(where('?s| is| are| did i put| did i leave| did i place| have i put| have i left| did i keep)"
         r"|(can you |could you |please )?(find|locate|search for|look for|looking for)( me)?"
         r"|have you seen|did you see|do you see|can you see|i can'?t find|i cannot find|i can'?t see|i lost|i'?ve lost|i misplaced"
         r"|i'?ve misplaced|do you know where)\s+(?P<obj>.+)")
_FIND_WHERE = r"\bwhere (might |could |would |can |did |do )?(?P<obj>(my|the|our|his|her) .+?)( is| are| be| went| could be| might be)?$"
_CHECK_IN = (r"\b(how|help|hell|cup|hal) am i\b|\bhow('?s| is| are) (my|the) (heart|pulse|heartbeat|heart rate|beat)\b"
             r"|\bmy (heart|pulse|heart rate|heartbeat)\b|\bheart ?rate\b|\bcheck (on )?(me|my (heart|pulse|health))\b"
             r"|\bhow do i (feel|look)\b|\bwhat'?s my (pulse|heart|health)\b")
_RELAX = (r"\bbreathe?\b|\bbreathing\b|\brelax\b|\bcalm (me |myself )?down\b|\bcalm me\b"
          r"|\bi'?m (so |very |really )?(stressed|anxious|nervous|worried|panicking|overwhelmed|tense|scared)\b"
          r"|\bi feel (so |very |really )?(stressed|anxious|nervous|worried|panicky|overwhelmed|tense|scared|on edge)\b")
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
    if t == "help am i":
        return it("check_in")  # a known misrecognition of "how am I?"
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
    m = re.search(_FIND, t) or re.search(_FIND_WHERE, t)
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
