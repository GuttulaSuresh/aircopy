from __future__ import annotations

import pyperclip

from .base import ClipboardBackend
from .item import ClipItem


class TextOnlyClipboard(ClipboardBackend):
    """Last-resort backend (pyperclip): plain text only."""

    name = "pyperclip"
    capabilities = {"text"}

    def read(self) -> ClipItem | None:
        text = pyperclip.paste()
        return ClipItem.from_text(text) if text else None

    def write(self, item: ClipItem, file_paths: list[str] | None = None) -> None:
        if item.kind == "files":
            pyperclip.copy("\n".join(file_paths or []))
        else:
            pyperclip.copy(item.text or "")
