"""T-34: the scoped language model. No network: a fake HTTPS connection and fake models."""
import asyncio
import json
import time

import pytest

from hub.llm import ClaudeLLM, MockLLM, clean, get_llm, serve
from hub.messages import LlmRequest

SORRY = "Sorry, I didn't catch that."  # any fallback sentence


class FakeConn:
    """Records requests; answers with the queued (status, body) pairs; an Exception in the queue is raised."""

    def __init__(self, answers):
        self.answers, self.sent, self.closed = list(answers), [], False

    def request(self, method, path, body=None, headers=None):
        self.sent.append((method, path, json.loads(body), headers))

    def getresponse(self):
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        status, body = a
        return type("R", (), {"status": status, "read": lambda self: json.dumps(body).encode()})()

    def connect(self):
        pass

    def close(self):
        self.closed = True


def reply_body(*blocks, stop="end_turn"):
    return {"content": list(blocks), "stop_reason": stop}


def req(kind="chat", text="what day is it", fallback=SORRY):
    return LlmRequest(ts=0, ref=1, kind=kind, text=text, fallback=fallback, context="It is Sunday.")


def test_claude_request_shape_and_reply_text():
    conn = FakeConn([(200, reply_body({"type": "thinking", "thinking": "", "signature": "x"},
                                      {"type": "text", "text": "It's **Sunday**, a lovely day."}))])
    llm = ClaudeLLM(api_key="test-key", connection_factory=lambda: conn)
    assert llm.reply(req()) == "It's Sunday, a lovely day."            # thinking skipped, markdown gone
    method, path, body, headers = conn.sent[0]
    assert (method, path) == ("POST", "/v1/messages")
    assert headers["x-api-key"] == "test-key" and headers["anthropic-version"] == "2026-10-21"
    assert body["model"] == "claude-haiku-5-5" and body["output_config"] == {"effort": "low"}
    assert not {"temperature", "top_p", "top_k"} & set(body)            # these are a 400 on this model
    assert "what day is it" in body["messages"][0]["content"] and "Sunday" in body["messages"][0]["content"]


def test_claude_refusal_cutoff_and_http_error_mean_fallback():
    for answer in ((200, reply_body({"type": "text", "text": "No."}, stop="refusal")),
                   (200, reply_body({"type": "text", "text": "It is a"}, stop="max_tokens")),
                   (529, {"type": "error", "error": {"type": "overloaded_error"}})):
        llm = ClaudeLLM(api_key="k", connection_factory=lambda: FakeConn([answer]))
        assert llm.reply(req()) is None


def test_a_stale_kept_connection_is_retried_once_on_a_new_one():
    conns = [FakeConn([ConnectionResetError("idle")]), FakeConn([(200, reply_body({"type": "text", "text": "Hello!"}))])]
    llm = ClaudeLLM(api_key="k", connection_factory=lambda: conns.pop(0))
    llm.warm_up()                                                       # the kept connection
    assert llm.reply(req()) == "Hello!"
    llm2 = ClaudeLLM(api_key="k", connection_factory=lambda: FakeConn([ConnectionRefusedError("offline")]))
    with pytest.raises(OSError):                                       # a fresh connection fails: no retry loop
        llm2.reply(req())


def test_backends_and_missing_key(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert get_llm("templates") is None and isinstance(get_llm("mock"), MockLLM)
    with pytest.raises(ValueError):
        get_llm("claude")


def test_clean_keeps_speakable_sentences():
    assert clean('"Hello there."') == "Hello there."
    assert clean("  ") is None and clean("***") is None
    long = "First sentence here is fine. " * 20
    out = clean(long, max_chars=100)
    assert out.endswith(".") and len(out) <= 100


async def test_serve_says_the_fallback_when_the_model_is_slow_or_fails():
    class Slow:
        def reply(self, r):
            time.sleep(0.5)
            return "too late"

    class Broken:
        def reply(self, r):
            raise RuntimeError("boom")

    for llm, want, from_model in ((MockLLM(), None, True), (Slow(), SORRY, False), (Broken(), SORRY, False)):
        q, out = asyncio.Queue(), []
        task = asyncio.create_task(serve(llm, q, out.append, timeout_s=0.2))
        q.put_nowait(req())
        t0 = time.monotonic()
        while not out and time.monotonic() - t0 < 2:
            await asyncio.sleep(0.02)
        task.cancel()
        assert out and out[0].ref == 1 and out[0].from_model is from_model
        assert want is None or out[0].text == want
        assert time.monotonic() - t0 < 0.45                             # the fallback does not wait for the model


def test_the_model_is_told_not_to_say_the_voice_commands():
    from hub import intent
    from hub.llm import SYSTEM

    for word in ("stop", "quiet", "enough"):    # "stop", "be quiet", "that's enough" cut the station off (barge-in)
        assert f'"{word}"' in SYSTEM
    assert intent.parse("stop").kind == intent.parse("be quiet").kind == intent.parse("that's enough").kind == "stop"


# ---- ElevenLabs agent backend
def eleven(conn_answers):
    conns = []

    def factory():
        conns.append(FakeConn(conn_answers))
        return conns[-1]

    return conns, factory


def test_elevenlabs_makes_a_conversation_then_asks_and_reads_the_agent_text():
    from hub.llm import ElevenLabsLLM

    answers = [(200, {"conversation_id": "conv_1"}),
               (200, {"status": "completed", "output": [{"role": "agent", "type": "text", "text": "It's Sunday."}]}),
               (200, {"conversation_id": "conv_2"})]
    conns, factory = eleven(answers)
    llm = ElevenLabsLLM(api_key="k", agent_id="agent_abc123456", connection_factory=factory)
    assert llm.reply(req()) == "It's Sunday."
    sent = conns[0].sent
    assert sent[0][1] == "/v1/convai/conversations" and sent[0][2]["agent"] == {"type": "persisted",
                                                                               "agent_id": "agent_abc123456"}
    assert sent[1][1] == "/v1/convai/conversations/conv_1/messages" and sent[1][3]["xi-api-key"] == "k"
    assert sent[1][2]["input"][0]["content"][0]["text"].count("what day is it") == 1
    llm.prepare()                                                      # the next answer gets a fresh conversation
    assert conns[0].sent[2][1] == "/v1/convai/conversations" and llm._conversation == "conv_2"
    llm.prepare()                                                      # already prepared: nothing sent
    assert len(conns[0].sent) == 3


def test_elevenlabs_failed_turns_mean_fallback_and_config_errors_are_clear(monkeypatch):
    from hub.llm import ElevenLabsLLM

    for turn in ((200, {"status": "timed_out", "output": []}), (404, {"detail": "no agent"}),
                 (200, {"status": "completed", "output": []})):
        _, factory = eleven([(200, {"conversation_id": "c"}), turn])
        assert ElevenLabsLLM(api_key="k", agent_id="a", connection_factory=factory).reply(req()) is None
    monkeypatch.delenv("ELEVENLABS_AGENT_ID", raising=False)
    monkeypatch.setenv("ELEVENLABS_API_KEY", "k")
    with pytest.raises(ValueError, match="AGENT_ID"):
        get_llm("elevenlabs")
