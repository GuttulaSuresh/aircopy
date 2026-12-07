from __future__ import annotations

import abc
import logging
import sys
import time

from .item import ClipItem

log = logging.getLogger("aircopy.clipboard")


class ClipboardBackend(abc.ABC):
    """Read/write the OS clipboard as ClipItems."""

    name = "base"
    #: what this backend can carry; reported in the UI so users know what to expect
    capabilities: set[str] = {"text"}

    @abc.abstractmethod
    def read(self) -> ClipItem | None: ...

    @abc.abstractmethod
    def write(self, item: ClipItem, file_paths: list[str] | None = None) -> None:
        """Place ``item`` on the clipboard. For files, ``file_paths`` are the
        already-received local copies (top-level entries)."""

    def change_token(self) -> object:
        """Cheap value that changes whenever the clipboard changes."""
        item = self.read()
        return item.digest() if item else None

    def wait_for_change(self, before: object, timeout_s: float = 0.5) -> bool:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if self.change_token() != before:
                return True
            time.sleep(0.03)
        return False


def create_backend(name: str = "auto") -> ClipboardBackend:
    if name == "memory":
        from .memory import MemoryClipboard

        return MemoryClipboard()
    try:
        if sys.platform == "win32":
            from .windows import WindowsClipboard

            return WindowsClipboard()
        if sys.platform == "darwin":
            from .macos import MacClipboard

            return MacClipboard()
        from .linux import LinuxClipboard

        return LinuxClipboard()
    except Exception as exc:  # missing native bindings -> degrade to text-only
        log.warning("native clipboard unavailable (%s); falling back to text-only pyperclip", exc)
        from .textonly import TextOnlyClipboard

        return TextOnlyClipboard()
