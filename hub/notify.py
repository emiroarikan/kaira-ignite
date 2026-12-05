"""T-18: tell the family when the station calls for help (D-016, proposed): a POST to an n8n webhook.

n8n then sends the message on (Telegram in docs/n8n-alert-workflow.json; WhatsApp, SMS or e-mail are a change in
n8n only). Without N8N_WEBHOOK_URL nothing leaves the station and the screen says the call is simulated.

Events (JSON body):
  {"event": "call_for_help", "reason": "no answer after a fall" | "call button" | ..., "time": "14:32",
   "ts": 1796...,  "heart_rate": 92 | null, "person": "...", "station": "...", "text": "<ready to send>"}
  {"event": "all_clear", ... "text": "<they said they are okay>"}   when the person cancels after a call
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Awaitable, Callable, Optional

from .messages import CallRequest, StressEvent, UiState

log = logging.getLogger(__name__)

OnResult = Callable[[str], Awaitable[None]]


def _clock(ts: float) -> str:
    return time.strftime("%H:%M", time.localtime(ts))


class Notifier:
    def __init__(self, url: Optional[str] = None, person: Optional[str] = None, contact: Optional[str] = None,
                 station: Optional[str] = None, post: Optional[Callable[[str, dict], Awaitable[bool]]] = None,
                 retries: int = 3) -> None:
        url = url if url is not None else os.environ.get("N8N_WEBHOOK_URL", "")
        self.url = url if url and "<" not in url else ""
        self.person = person or os.environ.get("PERSON_NAME") or "Your relative"
        self.contact = contact or os.environ.get("CONTACT_NAME") or "Your family"
        self.station = station or os.environ.get("STATION_NAME") or "KAIRA station"
        self.post, self.retries = post or _post_json, retries
        self._hr: Optional[float] = None
        self._mode = "ok"
        self._called = False   # a call went out and was not cleared yet

    def payload(self, event: str, ts: float, reason: str = "") -> dict:
        hr = f" Heart rate {round(self._hr)} bpm." if self._hr is not None else ""
        if event == "call_for_help":
            text = f"🚨 {self.station}: {self.person} may need help ({reason}) at {_clock(ts)}.{hr} Please check on them now."
        else:
            text = f"✅ {self.station}: {self.person} said they are okay at {_clock(ts)}. No need to come."
        return {"event": event, "reason": reason, "time": _clock(ts), "ts": ts,
                "heart_rate": None if self._hr is None else round(self._hr), "person": self.person,
                "station": self.station, "text": text}

    async def send(self, body: dict) -> bool:
        if not self.url:
            log.warning("ALERT (simulated, no N8N_WEBHOOK_URL): %s", body["text"])
            return False
        for attempt in range(self.retries):
            try:
                if await self.post(self.url, body):
                    log.info("alert sent: %s", body["event"])
                    return True
            except Exception as e:  # noqa: BLE001 - keep trying, never crash the station over a message
                log.warning("alert attempt %d failed: %s", attempt + 1, e)
            if attempt < self.retries - 1:  # no wait after the last try: the screen should say so at once
                await asyncio.sleep(1 + 2 * attempt)
        log.error("alert could not be sent after %d attempts", self.retries)
        return False

    async def handle(self, msg: object, on_result: Optional[OnResult] = None) -> None:
        if isinstance(msg, UiState):
            if msg.hr_bpm is not None:
                self._hr = msg.hr_bpm
            if self._called and self._mode == "calling" and msg.mode == "ok":  # cancelled after the call
                self._called = False
                await self.send(self.payload("all_clear", msg.ts))
            self._mode = msg.mode
        elif isinstance(msg, CallRequest):
            self._called = True
            if on_result and self.url:
                await on_result("Sending an alert…")
            ok = await self.send(self.payload("call_for_help", msg.ts, msg.reason))
            if on_result:
                if ok:
                    await on_result(f"{self.contact} has been notified")
                elif self.url:
                    await on_result("I could not reach anyone. If you can, call for help yourself")
                else:
                    await on_result("Demo: a real call would start here")
        elif isinstance(msg, StressEvent):
            log.info("stress event: %s %.2f (%s)", msg.level, msg.score, msg.reason)

    async def run(self, q: asyncio.Queue, on_result: Optional[OnResult] = None) -> None:
        while True:
            await self.handle(await q.get(), on_result)


async def _post_json(url: str, body: dict) -> bool:
    import aiohttp

    from voice.cloud import tls_context  # certifi's CA bundle: python.org Python on a Mac has none

    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=6)) as s:
        async with s.post(url, json=body, ssl=tls_context()) as r:
            if r.status >= 400:
                raise RuntimeError(f"HTTP {r.status}")
            return True


if __name__ == "__main__":  # python -m hub.notify --test : sends ONE clearly marked test alert
    import argparse

    ap = argparse.ArgumentParser(prog="hub.notify")
    ap.add_argument("--test", action="store_true", help="send one test alert through N8N_WEBHOOK_URL")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO)
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass
    if a.test:
        n = Notifier()
        body = n.payload("call_for_help", time.time(), "TEST, please ignore")
        body["text"] = "🧪 TEST from " + n.station + ": this is only a test of the KAIRA alert."
        print("sent" if asyncio.run(n.send(body)) else "NOT sent (see above)")
