"""In-memory, auto-expiring transfer history. Nothing is written to disk."""
from __future__ import annotations

import threading
import time
import uuid
from dataclasses import asdict, dataclass, field

from ..config import PrivacySettings


@dataclass
class HistoryEntry:
    direction: str  # "sent" | "received" | "returned" | "cancelled" | "failed"
    kind: str
    summary: str
    size: int
    peer: str = ""
    status: str = "ok"
    sensitive: bool = False
    ts: float = field(default_factory=time.time)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])


class History:
    def __init__(self, privacy: PrivacySettings):
        self.privacy = privacy
        self._items: list[HistoryEntry] = []
        self._lock = threading.Lock()

    def add(self, direction: str, meta: dict, peer: str = "", status: str = "ok", sensitive: bool = False) -> HistoryEntry | None:
        if not self.privacy.keep_history:
            return None
        summary = meta.get("summary", "")
        if sensitive or not self.privacy.history_store_previews:
            summary = f"{meta.get('kind', 'item').replace('_', ' ').title()} (hidden)"
        e = HistoryEntry(direction, meta.get("kind", "?"), summary, int(meta.get("size", 0)), peer, status, sensitive)
        with self._lock:
            self._items.append(e)
            del self._items[:-200]
        return e

    def purge(self) -> None:
        cutoff = time.time() - self.privacy.history_ttl_s
        with self._lock:
            self._items = [e for e in self._items if e.ts >= cutoff]

    def clear(self) -> None:
        with self._lock:
            self._items.clear()

    def list(self) -> list[dict]:
        self.purge()
        with self._lock:
            return [asdict(e) for e in reversed(self._items)]
