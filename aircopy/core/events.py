"""Tiny async pub/sub used to push live state to the dashboard."""
from __future__ import annotations

import asyncio
import time
from typing import Any


class EventBus:
    def __init__(self) -> None:
        self._subs: set[asyncio.Queue] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self.recent: list[dict] = []  # last few events, for tests and late subscribers

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)

    def emit(self, type_: str, **data: Any) -> None:
        """Thread-safe: may be called from the camera thread."""
        ev = {"type": type_, "ts": time.time(), **data}
        loop = self._loop
        if loop is None:
            self._deliver(ev)
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            self._deliver(ev)
        else:
            loop.call_soon_threadsafe(self._deliver, ev)

    def _deliver(self, ev: dict) -> None:
        if ev["type"] != "camera":
            self.recent.append(ev)
            del self.recent[:-100]
        for q in list(self._subs):
            try:
                q.put_nowait(ev)
            except asyncio.QueueFull:
                pass  # slow subscriber: drop rather than block the agent
