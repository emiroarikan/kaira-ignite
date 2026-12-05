"""The prebaked sentences (voice/phrases.py) cover what the hub says word for word, so it plays offline."""
import time

from hub import brain, guide
from voice.phrases import FIXED, personal


def test_every_guidance_nudge_is_prebaked():
    for facing_station in (True, False):
        for right, forward in ((0.8, 0.1), (-0.8, 0.1), (0.1, 0.8), (0.1, -0.8)):
            sentence = guide.nudge_words(right, forward, facing_station) + "."
            assert sentence in FIXED, sentence


def test_no_duplicates():
    assert len(FIXED) == len(set(FIXED))


def test_fall_prompts_and_sentence_variants_are_prebaked():
    for t in (brain.FALL_PROMPT, brain.FALL_LAST_PROMPT, *brain.WAKE_REPLIES, *brain.THANKS_WORDS,
              *brain.CLOSE_WORDS):
        assert t in FIXED, t


def test_greetings_with_and_without_the_name_are_prebaked():
    day = [time.mktime((2026, 12, 6, h, 0, 0, 0, 0, -1)) for h in (2, 9, 14, 20)]  # each part of the day
    for ts in day:
        assert brain.arrival_words(ts) in FIXED
        assert brain._greeting(ts) + "! How can I help?" in FIXED
        assert brain.arrival_words(ts, "Anna") in personal("Anna")
    assert personal("") == []


def test_fillers_are_prebaked():
    from voice.speaker import FILLERS

    for f in FILLERS:
        assert f in FIXED, f


def test_the_describe_lead_in_is_prebaked():
    assert brain.LOOK_LEAD_IN in FIXED
