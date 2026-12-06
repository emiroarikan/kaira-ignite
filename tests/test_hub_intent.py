import pytest

from hub.intent import parse

CASES = [
    # (what Whisper might write, kind, target, addressed)
    ("Jonathan, where is my phone?", "find", "phone", True),
    ("Hey Kira, where are my glasses", "find", "glasses", True),
    ("Keira where did I put the remote", "find", "remote", True),   # the old name still counts
    ("Kaira, how am I", "check_in", None, True),
    ("Johnathan, what's around me?", "describe", None, True),
    ("Jonathon where is my phone", "find", "phone", True),
    ("Jonathan, I can't find my keys", "find", "keys", True),
    ("Jonathan, have you seen my cup please?", "find", "cup", True),
    ("Jonathan what's around me", "describe", None, True),
    ("Jonathan, what can you see?", "describe", None, True),
    ("Jonathan, where am I?", "describe", None, True),
    ("Jonathan how am I", "check_in", None, True),
    ("Jonathan, how's my heart?", "check_in", None, True),
    ("Jonathan, I'm stressed", "relax", None, True),
    ("Jonathan, let's breathe", "relax", None, True),
    ("Help!", "help", None, False),
    ("Somebody help", "help", None, False),
    ("Please help me, I fell", "help", None, False),
    ("I need help", "help", None, False),
    ("Help, help!", "help", None, False),
    # what Whisper tiny made of "how am I" and "what's around me": not a call for help
    ("Help, am I?", "check_in", None, False),
    ("Cup, am I?", "check_in", None, False),
    ("Jonathan, less around me", "describe", None, True),
    ("Help me", "help", None, False),
    ("I fell", "help", None, False),
    ("I've fallen and I can't get up", "help", None, False),
    ("I'm not okay", "help", None, False),
    ("Call for help", "call", None, False),
    ("Jonathan call my daughter", "call", None, True),
    ("I'm okay", "im_ok", None, False),
    ("I'm fine, I don't need help", "im_ok", None, False),
    ("Yes please", "yes", None, False),
    ("No", "no", None, False),
    ("Thank you.", "thanks", None, False),
    ("Stop", "stop", None, False),                       # "stop" means stop talking, not "I'm okay"
    ("Jonathan, stop talking", "stop", None, True),
    ("That's enough", "stop", None, False),
    ("Be quiet please", "stop", None, False),
    ("Stop, I fell", "help", None, False),               # an emergency still wins
    ("the bus stop is near the shop", "unknown", None, False),
    ("Okay", "okay", None, False),                      # a bare acknowledgement, or "yes" to a question
    ("Done", "okay", None, False),
    ("Okay, where is my phone", "find", "phone", False),  # "okay" only counts on its own
    ("Not yet", "no", None, False),
    ("No, help me!", "help", None, False),               # "no" to "are you alright?" is not "I'm okay"
    ("No please help", "help", None, False),
    ("No, I'm fine", "im_ok", None, False),              # an explicit okay wins over a leading "no"
    ("No I'm okay", "im_ok", None, False),
    ("Nope, I'm good", "im_ok", None, False),
    ("No I'm not", "no", None, False),
    ("Nope", "no", None, False),
    ("No help needed", "im_ok", None, False),
    ("No, I don't need help", "im_ok", None, False),
    ("No thanks", "no", None, False),
    ("Jonathan", "wake", None, True),
    ("Hey Jonathan", "wake", None, True),
    ("Jonathan, good morning", "greeting", None, True),
    ("Jonathan, what is the capital of France", "unknown", None, True),
    ("so I told him the meeting is at five", "unknown", None, False),
    ("that was very helpful", "unknown", None, False),   # 'helpful' is not 'help'
]


@pytest.mark.parametrize("text,kind,target,addressed", CASES)
def test_parse(text, kind, target, addressed):
    i = parse(text)
    assert (i.kind, i.target, i.addressed) == (kind, target, addressed), text


def test_emergency_flag():
    assert parse("help").emergency and parse("call an ambulance").emergency and not parse("Jonathan, how am I").emergency


# ---- T-38: many ways to say the same thing (what Whisper writes: "what is around", "whats around", ...) ----
DESCRIBE_VARIANTS = [
    "what is around", "What's around?", "whats around", "what is around me", "what's around here", "what is around here",
    "what is around us", "what's around me right now", "what is here", "what is there", "what is nearby", "what's nearby",
    "what is near me", "what's close to me", "what do you see", "what can you see around", "what are you seeing",
    "what is in the room", "what's in this room", "what is in front of me", "what's in front of me", "what is on the table",
    "what is going on around me", "tell me what is around", "tell me what's around me", "can you tell me what is around me",
    "describe what is around", "look around", "have a look around", "look around the room", "what things are around",
    "which things are around me", "anything around me", "is there anything around", "what objects are there",
    "what objects do you see", "show me what's around", "what do I have around me", "what is around the table", "where am I",
]


@pytest.mark.parametrize("said", DESCRIBE_VARIANTS)
def test_describe_has_many_wordings(said):
    assert parse(said).kind == "describe"
    assert parse("Jonathan, " + said).kind == "describe" and parse("Jonathan, " + said).addressed


@pytest.mark.parametrize("said,kind,target", [
    ("help me find my phone", "find", "phone"), ("Jonathan help me find my keys", "find", "keys"),
    ("can you help me find my glasses", "find", "glasses"), ("do you know where my keys are", "find", "keys"),
    ("where might my phone be", "find", "phone"), ("where could the remote be", "find", "remote"),
    ("can you find my cup", "find", "cup"), ("where did I leave my glasses", "find", "glasses"),
    ("I misplaced my remote", "find", "remote"), ("could you look for my wallet", "find", "wallet"),
    ("where my phone is", "find", "phone"),
    ("how is my heart rate", "check_in", None), ("how's my pulse", "check_in", None), ("check on me", "check_in", None),
    ("how do I feel", "check_in", None), ("what is my heart rate", "check_in", None),
    ("help me breathe", "relax", None), ("help me relax", "relax", None), ("I'm panicking", "relax", None),
    ("I feel anxious", "relax", None), ("calm me down", "relax", None), ("breathing exercise", "relax", None),
])
def test_more_wordings_for_find_check_in_and_relax(said, kind, target):
    i = parse(said)
    assert i.kind == kind and (target is None or i.target == target)


@pytest.mark.parametrize("said", [
    "I can't breathe", "I cannot breathe", "I'm having trouble breathing", "I have chest pain", "my chest hurts",
    "I think I'm having a heart attack", "I feel dizzy", "I'm so faint", "help me get up", "Help!", "help me", "somebody please help",
])
def test_breathing_trouble_and_pain_are_emergencies_but_help_me_find_is_not(said):
    """"help me find my phone" used to start the fall alert; "I can't breathe" used to start the breathing exercise."""
    assert parse(said).emergency
