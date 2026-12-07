"""Optional shared clipboard: every new copy on this laptop goes to paired, online devices.

Loop prevention: content this agent wrote itself (a received drop or a synced
copy) is recognised by its sync key and never sent back out; changes within
1.5 s of such a write are ignored too. Secrets (passwords, keys, card numbers)
and files are never shared automatically; send those deliberately instead.
"""
from __future__ import annotations

import asyncio
import logging
import sys
import time

from ..core.coordinator import SYNC_ECHO_GUARD_S, sync_key
from ..security import sensitive

log = logging.getLogger("aircopy.edge")
POLL_S = 1.0 if sys.platform.startswith("linux") else 0.5  # Linux reads the whole clipboard to detect a change


class ClipboardSync:
    def __init__(self, agent):
        self.agent = agent
        self._task: asyncio.Task | None = None
        self._last_token: object = None
        self._last_sent_key = ""

    def start(self) -> None:
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()

    async def _run(self) -> None:
        cb = self.agent.clipboard
        try:
            self._last_token = await asyncio.to_thread(cb.change_token)  # never share what was there at start-up
        except Exception:
            self._last_token = None
        while True:
            await asyncio.sleep(POLL_S)
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.debug("clipboard sync tick failed", exc_info=True)

    async def tick(self) -> list[str]:
        cfg = self.agent.cfg
        cb = self.agent.clipboard
        token = await asyncio.to_thread(cb.change_token)
        if token == self._last_token:
            return []
        self._last_token = token
        if not cfg.edge.clipboard_sync:
            return []
        co = self.agent.coordinator
        if time.time() - co.last_applied_at < SYNC_ECHO_GUARD_S:
            return []
        item = await asyncio.to_thread(cb.read)
        if item is None or item.kind == "files" or item.size == 0 or item.size > cfg.edge.sync_max_kb * 1024:
            return []
        key = sync_key(item)
        if key in (co.last_applied_key, self._last_sent_key):
            return []
        if sensitive.detect("\n".join(x for x in (item.text, item.html) if x)):
            self.agent.bus.emit("sync_skipped", message="Not shared automatically: it looks like a password, key or card number.")
            return []
        self._last_sent_key = key
        return await co.sync_out(item)
