"""Linux clipboard via wl-clipboard (Wayland) or xclip (X11).

Limitation: these tools serve one MIME type per write, so rich text is written
as HTML only when there is no plain text alternative wanted; by default we
write plain text (universally pasteable). Files are written as
``x-special/gnome-copied-files`` (GNOME/Nautilus, also understood by Nemo,
Caja and Thunar); other targets fall back to the path list.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from urllib.parse import quote, unquote, urlparse

from .base import ClipboardBackend
from .item import ClipItem


class LinuxClipboard(ClipboardBackend):
    name = "linux"
    capabilities = {"text", "image", "files"}

    def __init__(self) -> None:
        self.wayland = bool(os.environ.get("WAYLAND_DISPLAY")) and shutil.which("wl-paste") is not None
        if not self.wayland and not shutil.which("xclip"):
            raise RuntimeError("install wl-clipboard (Wayland) or xclip (X11) for clipboard access")
        self.name = "wl-clipboard" if self.wayland else "xclip"

    # ---- low level -----------------------------------------------------
    def _targets(self) -> list[str]:
        cmd = ["wl-paste", "--list-types"] if self.wayland else ["xclip", "-selection", "clipboard", "-t", "TARGETS", "-o"]
        r = subprocess.run(cmd, capture_output=True, timeout=2)
        return r.stdout.decode(errors="ignore").split() if r.returncode == 0 else []

    def _get(self, target: str) -> bytes | None:
        cmd = ["wl-paste", "--no-newline", "--type", target] if self.wayland else ["xclip", "-selection", "clipboard", "-t", target, "-o"]
        r = subprocess.run(cmd, capture_output=True, timeout=3)
        return r.stdout if r.returncode == 0 else None

    def _set(self, target: str, data: bytes) -> None:
        cmd = ["wl-copy", "--type", target] if self.wayland else ["xclip", "-selection", "clipboard", "-t", target, "-i"]
        # xclip/wl-copy fork into the background to serve the selection
        subprocess.run(cmd, input=data, timeout=3, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # ---- API -----------------------------------------------------------
    def read(self) -> ClipItem | None:
        targets = self._targets()
        for t in ("x-special/gnome-copied-files", "text/uri-list"):
            if t in targets:
                raw = (self._get(t) or b"").decode(errors="ignore").splitlines()
                paths = [unquote(urlparse(line).path) for line in raw if line.startswith("file://")]
                if paths:
                    return ClipItem.from_paths(paths)
        if "image/png" in targets:
            png = self._get("image/png")
            if png:
                return ClipItem(kind="image", image_png=png)
        for t in ("text/plain;charset=utf-8", "UTF8_STRING", "text/plain", "STRING"):
            if t in targets or not targets:
                raw = self._get(t)
                if raw:
                    html = None
                    if "text/html" in targets:
                        h = self._get("text/html")
                        html = h.decode(errors="replace") if h else None
                    return ClipItem.from_text(raw.decode(errors="replace"), html=html)
        return None

    def write(self, item: ClipItem, file_paths: list[str] | None = None) -> None:
        if item.kind == "files":
            uris = ["file://" + quote(os.path.abspath(p)) for p in file_paths or []]
            self._set("x-special/gnome-copied-files", ("copy\n" + "\n".join(uris)).encode())
        elif item.kind == "image" and item.image_png:
            self._set("image/png", item.image_png)
        else:
            self._set("text/plain;charset=utf-8" if self.wayland else "UTF8_STRING", (item.text or "").encode())
