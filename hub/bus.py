"""A tiny asyncio publish/subscribe bus. Messages are dataclasses; subscribers pick message types."""
from __future__ import annotations

import asyncio
import logging
from collections import defaultdict

log = logging.getLogger(__name__)


class Bus:
    def __init__(self) -> None:
        self._subs: dict[type, list[asyncio.Queue]] = defaultdict(list)

    def subscribe(self, *types: type) -> asyncio.Queue:
        """One queue that receives every message of the given types."""
        q: asyncio.Queue = asyncio.Queue()
        for t in types:
            self._subs[t].append(q)
        return q

    def publish(self, msg: object) -> None:
        for q in self._subs.get(type(msg), ()):
            q.put_nowait(msg)
