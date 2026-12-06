"""T-38: the intent router (hub/intent_router.py). The rules stay in charge of safety; the router only repairs."""
import pytest

from hub.intent import parse
from hub.intent_router import (ALLOWED, FuzzyRouter, GemmaRouter, Refiner, get_refiner, parse_model_output)


@pytest.fixture
def fuzzy():
    return Refiner(FuzzyRouter())


def test_rules_backend_changes_nothing():
    r = get_refiner("rules")
    assert r.router is None and r.refine("Jonathan, wear is my fone") == "Jonathan, wear is my fone"


@pytest.mark.parametrize("said,expect", [
    ("Jonathan, wear is my fone", "jonathan where is my fone"),
    ("Jonathan watch around me", "jonathan what's around me"),
    ("Jonathan what is aroun me", "jonathan what's around me"),
    ("Jonathan, how is my hart", "jonathan how am i"),
    ("Jonathan lets breeth", "jonathan let's breathe"),
])
def test_fuzzy_repairs_what_whisper_tiny_hears(fuzzy, said, expect):
    assert fuzzy.refine(said) == expect


@pytest.mark.parametrize("said", [
    "I'm pretty hungry.", "I'm in there. Yeah. Bye.", "Just come here.", "Okay okay okay", "so anyway the car",
    "Jonathan tell me a joke", "Jonathan what time is it", "Jonathan whats the weather",
])
def test_fuzzy_leaves_room_talk_and_other_requests_alone(fuzzy, said):
    assert fuzzy.refine(said) == said


@pytest.mark.parametrize("said", ["Help", "help me", "I fell", "call for help", "stop", "yes", "no", "I'm okay", "Jonathan, I'm okay"])
def test_the_router_is_never_asked_about_what_the_rules_understand(said):
    class Boom:
        def route(self, text):
            raise AssertionError("the rules understood this, the router must not be asked")
    assert Refiner(Boom()).refine(said) == said


def test_a_router_cannot_produce_a_safety_intent():
    class Evil:
        def route(self, text):
            return "call for help"   # a rogue or confused model
    r = Refiner(Evil())
    assert r.refine("Jonathan, blah blah") == "Jonathan, blah blah"
    assert parse("jonathan help me").kind not in ALLOWED   # and help is not on the allowed list at all


def test_what_the_rules_already_understand_is_left_alone(fuzzy):
    assert parse("Jonathan lets breath").kind == "relax" and fuzzy.refine("Jonathan lets breath") == "Jonathan lets breath"


def test_the_wake_word_is_kept_only_if_it_was_said(fuzzy):
    assert fuzzy.refine("watch around me").startswith("what's around")
    assert fuzzy.refine("Jonathan watch around me").startswith("jonathan what's")


# ---- gemma: a fake model, the real one is gated and not installed here ----
class FakeLlama:
    def __init__(self, message=None, error=None):
        self.message, self.error, self.calls = message, error, []

    def create_chat_completion(self, **kw):
        self.calls.append(kw)
        if self.error:
            raise self.error
        return {"choices": [{"message": self.message}]}


def test_parse_openai_style_tool_calls():
    msg = {"tool_calls": [{"function": {"name": "find_object", "arguments": '{"target": "Glasses"}'}}]}
    assert parse_model_output(msg) == "where is my glasses"
    assert parse_model_output({"tool_calls": [{"function": {"name": "check_heart", "arguments": {}}}]}) == "how am i"


def test_parse_functiongemma_text_format():
    msg = {"content": "<start_function_call>call:find_object{target:<escape>phone<escape>}<end_function_call>"}
    assert parse_model_output(msg) == "where is my phone"
    assert parse_model_output({"content": "<start_function_call>call:start_breathing{}<end_function_call>"}) == "let's breathe"
    assert parse_model_output({"content": "I do not know"}) is None
    assert parse_model_output({"content": "call:launch_missiles{}"}) is None   # not one of our functions


def test_gemma_router_end_to_end_with_a_fake_model():
    llm = FakeLlama({"content": "<start_function_call>call:describe_surroundings{}<end_function_call>"})
    r = Refiner(GemmaRouter("none.gguf", fallback=FuzzyRouter(), llm=llm))
    assert r.refine("Jonathan, could you tell me about this room") == "jonathan what's around me"
    assert llm.calls and llm.calls[0]["temperature"] == 0.0


def test_gemma_router_falls_back_to_fuzzy_when_the_model_fails_or_is_unsure():
    broken = GemmaRouter("missing.gguf", fallback=FuzzyRouter(), llm=FakeLlama(error=RuntimeError("no model")))
    assert Refiner(broken).refine("Jonathan, wear is my fone") == "jonathan where is my fone"
    unsure = GemmaRouter("x.gguf", fallback=FuzzyRouter(), llm=FakeLlama({"content": "hmm"}))
    assert Refiner(unsure).refine("Jonathan watch around me") == "jonathan what's around me"
    assert Refiner(unsure).refine("Jonathan tell me a joke") == "Jonathan tell me a joke"


def test_gemma_without_the_package_still_works(monkeypatch):
    monkeypatch.setenv("INTENT_MODEL", "models/nothing.gguf")
    r = get_refiner("gemma")   # llama_cpp is not installed here: the fuzzy router answers
    assert r.refine("Jonathan watch around me") == "jonathan what's around me"


def test_unknown_backend_is_an_error():
    with pytest.raises(ValueError):
        get_refiner("magic")


def test_the_listener_gives_the_brain_the_repaired_text(monkeypatch):
    """hub/app.py wiring: INTENT_BACKEND=fuzzy -> the bus gets "what's around me", the screen still shows what was heard."""
    import asyncio

    from hub.app import _make_listener
    from hub.bus import Bus
    from hub.messages import UserUtterance

    class Ui:
        def __init__(self):
            self.heard = []

        async def push_heard(self, text):
            self.heard.append(text)

        async def push_listening(self, on):
            pass

    monkeypatch.setenv("INTENT_BACKEND", "fuzzy")
    monkeypatch.setenv("MIC_BACKEND", "none")
    bus, ui = Bus(), Ui()
    q = bus.subscribe(UserUtterance)
    listener = _make_listener(bus, ui, None, "mock")
    assert listener is not None

    async def go():
        await listener.on_text("Jonathan, watch around me")
        return await asyncio.wait_for(q.get(), 1)

    msg = asyncio.run(go())
    assert msg.text == "jonathan what's around me" and ui.heard == ["Jonathan, watch around me"]


def test_a_router_that_raises_gives_back_the_text_as_heard():
    from hub.intent_router import Refiner

    class Broken:
        def route(self, text):
            raise RuntimeError("boom")

    assert Refiner(Broken()).refine("Jonathan, less around me") == "Jonathan, less around me"
