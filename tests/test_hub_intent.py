import pytest

from hub.intent import parse

CASES = [
    # (what Whisper might write, kind, target, addressed)
    ("Kaira, where is my phone?", "find", "phone", True),
    ("Hey Kira, where are my glasses", "find", "glasses", True),
    ("Keira where did I put the remote", "find", "remote", True),
    ("Kaira, I can't find my keys", "find", "keys", True),
    ("Kaira, have you seen my cup please?", "find", "cup", True),
    ("Kaira what's around me", "describe", None, True),
    ("Kaira, what can you see?", "describe", None, True),
    ("Kaira, where am I?", "describe", None, True),
    ("Kaira how am I", "check_in", None, True),
    ("Kaira, how's my heart?", "check_in", None, True),
    ("Kaira, I'm stressed", "relax", None, True),
    ("Kaira, let's breathe", "relax", None, True),
    ("Help!", "help", None, False),
    ("Somebody help", "help", None, False),
    ("Please help me, I fell", "help", None, False),
    ("I need help", "help", None, False),
    ("Help, help!", "help", None, False),
    # what Whisper tiny made of "how am I" and "what's around me": not a call for help
    ("Help, am I?", "check_in", None, False),
    ("Cup, am I?", "check_in", None, False),
    ("Kaira, less around me", "describe", None, True),
    ("Help me", "help", None, False),
    ("I fell", "help", None, False),
    ("I've fallen and I can't get up", "help", None, False),
    ("I'm not okay", "help", None, False),
    ("Call for help", "call", None, False),
    ("Kaira call my daughter", "call", None, True),
    ("I'm okay", "im_ok", None, False),
    ("I'm fine, I don't need help", "im_ok", None, False),
    ("Yes please", "yes", None, False),
    ("No", "no", None, False),
    ("Thank you.", "thanks", None, False),
    ("Stop", "stop", None, False),                       # "stop" means stop talking, not "I'm okay"
    ("Kaira, stop talking", "stop", None, True),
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
    ("Kaira", "wake", None, True),
    ("Hey Kaira", "wake", None, True),
    ("Kaira, good morning", "greeting", None, True),
    ("Kaira, what is the capital of France", "unknown", None, True),
    ("so I told him the meeting is at five", "unknown", None, False),
    ("that was very helpful", "unknown", None, False),   # 'helpful' is not 'help'
]


@pytest.mark.parametrize("text,kind,target,addressed", CASES)
def test_parse(text, kind, target, addressed):
    i = parse(text)
    assert (i.kind, i.target, i.addressed) == (kind, target, addressed), text


def test_emergency_flag():
    assert parse("help").emergency and parse("call an ambulance").emergency and not parse("Kaira, how am I").emergency
