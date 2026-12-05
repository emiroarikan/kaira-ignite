"""The prebaked sentences (voice/phrases.py) cover what the hub says word for word, so it plays offline."""
from hub import guide
from voice.phrases import FIXED


def test_every_guidance_nudge_is_prebaked():
    for facing_station in (True, False):
        for right, forward in ((0.8, 0.1), (-0.8, 0.1), (0.1, 0.8), (0.1, -0.8)):
            sentence = guide.nudge_words(right, forward, facing_station) + "."
            assert sentence in FIXED, sentence


def test_no_duplicates():
    assert len(FIXED) == len(set(FIXED))
