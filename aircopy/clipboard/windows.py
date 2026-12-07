"""Windows clipboard via pywin32 (Win32 clipboard API).

Formats: CF_UNICODETEXT, "HTML Format" (CF_HTML), "Rich Text Format",
CF_DIB + "PNG" for images, CF_HDROP for files/folders.
No special permissions are required on Windows.
"""
from __future__ import annotations

import io
import re
import struct
import time
from contextlib import contextmanager

import pywintypes  # type: ignore[import-not-found]
import win32clipboard as wc  # type: ignore[import-not-found]
import win32con  # type: ignore[import-not-found]
from PIL import Image, ImageGrab

from .base import ClipboardBackend
from .item import ClipItem

CF_HTML = wc.RegisterClipboardFormat("HTML Format")
CF_RTF = wc.RegisterClipboardFormat("Rich Text Format")
CF_PNG = wc.RegisterClipboardFormat("PNG")
CF_DROPEFFECT = wc.RegisterClipboardFormat("Preferred DropEffect")
DROPEFFECT_COPY = 1


@contextmanager
def _open_clipboard(retries: int = 20):
    # Another process may hold the clipboard briefly; retry instead of failing.
    for i in range(retries):
        try:
            wc.OpenClipboard()
            break
        except pywintypes.error:
            if i == retries - 1:
                raise
            time.sleep(0.025)
    try:
        yield
    finally:
        wc.CloseClipboard()


def parse_cf_html(raw: bytes) -> str:
    head = raw[:400].decode("ascii", "ignore")
    s = re.search(r"StartFragment:(\d+)", head)
    e = re.search(r"EndFragment:(\d+)", head)
    if s and e:
        return raw[int(s.group(1)) : int(e.group(1))].decode("utf-8", "replace")
    return raw.decode("utf-8", "replace")


def build_cf_html(fragment: str) -> bytes:
    fragment = re.sub(r"(?is)^.*?<body[^>]*>|</body>.*$", "", fragment)  # unwrap full documents
    tpl = "Version:0.9\r\nStartHTML:{:010d}\r\nEndHTML:{:010d}\r\nStartFragment:{:010d}\r\nEndFragment:{:010d}\r\n"
    prefix, suffix = "<html><body><!--StartFragment-->", "<!--EndFragment--></body></html>"
    start_html = len(tpl.format(0, 0, 0, 0).encode())
    start_frag = start_html + len(prefix.encode())
    end_frag = start_frag + len(fragment.encode())
    end_html = end_frag + len(suffix.encode())
    return (tpl.format(start_html, end_html, start_frag, end_frag) + prefix + fragment + suffix).encode()


def build_dropfiles(paths: list[str]) -> bytes:
    # DROPFILES { DWORD pFiles; POINT pt; BOOL fNC; BOOL fWide; } followed by a
    # double-NUL-terminated list of UTF-16 paths.
    header = struct.pack("<IiiII", 20, 0, 0, 0, 1)
    return header + ("\0".join(paths) + "\0\0").encode("utf-16-le")


class WindowsClipboard(ClipboardBackend):
    name = "win32"
    capabilities = {"text", "rich_text", "image", "files"}

    def change_token(self) -> object:
        return wc.GetClipboardSequenceNumber()

    def read(self) -> ClipItem | None:
        files = text = html = rtf = None
        has_image = False
        with _open_clipboard():
            if wc.IsClipboardFormatAvailable(win32con.CF_HDROP):
                files = list(wc.GetClipboardData(win32con.CF_HDROP))
            elif wc.IsClipboardFormatAvailable(CF_PNG) or wc.IsClipboardFormatAvailable(win32con.CF_DIB):
                has_image = True
                if wc.IsClipboardFormatAvailable(CF_PNG):
                    png = wc.GetClipboardData(CF_PNG)
                    if png:
                        return ClipItem(kind="image", image_png=bytes(png))
            if wc.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
                text = wc.GetClipboardData(win32con.CF_UNICODETEXT)
            if wc.IsClipboardFormatAvailable(CF_HTML):
                html = parse_cf_html(wc.GetClipboardData(CF_HTML))
            if wc.IsClipboardFormatAvailable(CF_RTF):
                rtf = wc.GetClipboardData(CF_RTF).decode("latin-1", "replace")
        if files:
            return ClipItem.from_paths(files)
        if has_image and not text:
            img = ImageGrab.grabclipboard()  # Pillow decodes CF_DIB robustly (opens clipboard itself)
            if isinstance(img, Image.Image):
                buf = io.BytesIO()
                img.save(buf, "PNG")
                return ClipItem(kind="image", image_png=buf.getvalue())
        if text:
            return ClipItem.from_text(text, html=html, rtf=rtf)
        return None

    def write(self, item: ClipItem, file_paths: list[str] | None = None) -> None:
        with _open_clipboard():
            wc.EmptyClipboard()
            if item.kind == "files":
                wc.SetClipboardData(win32con.CF_HDROP, build_dropfiles([str(p) for p in file_paths or []]))
                wc.SetClipboardData(CF_DROPEFFECT, struct.pack("<I", DROPEFFECT_COPY))
                return
            if item.kind == "image" and item.image_png:
                img = Image.open(io.BytesIO(item.image_png))
                bmp = io.BytesIO()
                img.convert("RGB").save(bmp, "BMP")
                wc.SetClipboardData(win32con.CF_DIB, bmp.getvalue()[14:])  # strip BITMAPFILEHEADER
                wc.SetClipboardData(CF_PNG, item.image_png)  # keeps transparency for apps that read PNG
                return
            wc.SetClipboardData(win32con.CF_UNICODETEXT, item.text or "")
            if item.html:
                wc.SetClipboardData(CF_HTML, build_cf_html(item.html))
            if item.rtf:
                wc.SetClipboardData(CF_RTF, item.rtf.encode("latin-1", "replace"))
