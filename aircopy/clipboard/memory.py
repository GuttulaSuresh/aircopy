from __future__ import annotations

import threading

from .base import ClipboardBackend
from .item import ClipItem


class MemoryClipboard(ClipboardBackend):
    """In-process clipboard used by tests and `--clipboard memory` demo mode."""

    name = "memory"
    capabilities = {"text", "rich_text", "image", "files"}

    def __init__(self) -> None:
        self._item: ClipItem | None = None
        self.written_paths: list[str] = []
        self._seq = 0
        self._lock = threading.Lock()

    def read(self) -> ClipItem | None:
        with self._lock:
            return self._item

    def write(self, item: ClipItem, file_paths: list[str] | None = None) -> None:
        with self._lock:
            self._item = item
            self.written_paths = list(file_paths or [])
            self._seq += 1

    def change_token(self) -> object:
        return self._seq
