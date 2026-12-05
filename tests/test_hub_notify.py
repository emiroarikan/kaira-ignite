import hub.notify as notify_mod
from hub.messages import CallRequest, UiState
from hub.notify import Notifier


async def _no_sleep(_s):
    return None


def make(sent, fail_times=0, url="https://n8n.example/webhook/kaira"):
    calls = {"n": 0}

    async def post(u, body):
        calls["n"] += 1
        if calls["n"] <= fail_times:
            raise ConnectionError("offline")
        sent.append((u, body))
        return True

    return Notifier(url=url, person="Margaret", contact="Anna", station="Kitchen station", post=post), calls


async def test_call_sends_one_clear_message_and_tells_the_screen(monkeypatch):
    monkeypatch.setattr(notify_mod.asyncio, "sleep", _no_sleep)
    sent, notices = [], []

    async def on_result(t):
        notices.append(t)

    n, _ = make(sent)
    await n.handle(UiState(ts=1, mode="fall_alert", message="", hr_bpm=92))
    await n.handle(CallRequest(ts=100, reason="no answer after a fall"), on_result)
    body = sent[0][1]
    assert body["event"] == "call_for_help" and body["heart_rate"] == 92 and body["reason"] == "no answer after a fall"
    assert "Margaret may need help (no answer after a fall)" in body["text"] and "92 bpm" in body["text"]
    assert notices == ["Sending an alert…", "Anna has been notified"]


async def test_all_clear_after_a_cancelled_call(monkeypatch):
    monkeypatch.setattr(notify_mod.asyncio, "sleep", _no_sleep)
    sent = []
    n, _ = make(sent)
    await n.handle(CallRequest(ts=100, reason="call button"))
    await n.handle(UiState(ts=101, mode="calling", message=""))
    await n.handle(UiState(ts=130, mode="ok", message=""))
    assert [b["event"] for _, b in sent] == ["call_for_help", "all_clear"] and "said they are okay" in sent[1][1]["text"]


async def test_retries_then_gives_an_honest_screen_message(monkeypatch):
    monkeypatch.setattr(notify_mod.asyncio, "sleep", _no_sleep)
    sent, notices = [], []

    async def on_result(t):
        notices.append(t)

    n, calls = make(sent, fail_times=2)
    await n.handle(CallRequest(ts=100, reason="call button"), on_result)
    assert calls["n"] == 3 and len(sent) == 1 and notices[-1] == "Anna has been notified"
    n2, _ = make([], fail_times=9)
    notices.clear()
    await n2.handle(CallRequest(ts=100, reason="call button"), on_result)
    assert notices[-1].startswith("I could not reach anyone")


async def test_without_a_webhook_nothing_leaves_and_the_screen_says_demo():
    notices = []

    async def on_result(t):
        notices.append(t)

    n = Notifier(url="")
    await n.handle(CallRequest(ts=100, reason="call button"), on_result)
    assert notices == ["Demo: a real call would start here"]


async def test_no_wait_after_the_last_failed_attempt(monkeypatch):
    waits = []

    async def record(s):
        waits.append(s)

    monkeypatch.setattr(notify_mod.asyncio, "sleep", record)
    n, calls = make([], fail_times=99)
    assert await n.send({"event": "call_for_help", "text": "x"}) is False
    assert calls["n"] == 3 and waits == [1, 3]
