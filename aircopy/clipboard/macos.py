"""macOS clipboard via AppKit's NSPasteboard (pyobjc).

Formats: public.utf8-plain-text, public.html, public.rtf, public.png /
public.tiff, and file URLs. Reading/writing the pasteboard needs no
permission; simulating Cmd+C / Cmd+V (see keys.py) needs Accessibility access.
"""
from __future__ import annotations

import io

from AppKit import (  # type: ignore[import-not-found]
    NSPasteboard,
    NSPasteboardTypeHTML,
    NSPasteboardTypePNG,
    NSPasteboardTypeRTF,
    NSPasteboardTypeString,
    NSPasteboardTypeTIFF,
    NSPasteboardURLReadingFileURLsOnlyKey,
)
from Foundation import NSURL, NSData  # type: ignore[import-not-found]
from PIL import Image

from .base import ClipboardBackend
from .item import ClipItem


def _nsdata(b: bytes):
    return NSData.dataWithBytes_length_(b, len(b))


class MacClipboard(ClipboardBackend):
    name = "appkit"
    capabilities = {"text", "rich_text", "image", "files"}

    def __init__(self) -> None:
        self.pb = NSPasteboard.generalPasteboard()

    def change_token(self) -> object:
        return self.pb.changeCount()

    def read(self) -> ClipItem | None:
        pb = self.pb
        urls = pb.readObjectsForClasses_options_([NSURL], {NSPasteboardURLReadingFileURLsOnlyKey: True})
        if urls:
            return ClipItem.from_paths([str(u.path()) for u in urls])

        types = set(pb.types() or [])
        if NSPasteboardTypePNG in types or NSPasteboardTypeTIFF in types:
            data = pb.dataForType_(NSPasteboardTypePNG)
            if data is not None:
                return ClipItem(kind="image", image_png=bytes(data))
            tiff = pb.dataForType_(NSPasteboardTypeTIFF)
            if tiff is not None and NSPasteboardTypeString not in types:
                buf = io.BytesIO()
                Image.open(io.BytesIO(bytes(tiff))).save(buf, "PNG")
                return ClipItem(kind="image", image_png=buf.getvalue())

        text = pb.stringForType_(NSPasteboardTypeString)
        if text is None:
            return None
        html = pb.stringForType_(NSPasteboardTypeHTML) if NSPasteboardTypeHTML in types else None
        rtf_data = pb.dataForType_(NSPasteboardTypeRTF) if NSPasteboardTypeRTF in types else None
        rtf = bytes(rtf_data).decode("latin-1", "replace") if rtf_data is not None else None
        return ClipItem.from_text(str(text), html=str(html) if html else None, rtf=rtf)

    def write(self, item: ClipItem, file_paths: list[str] | None = None) -> None:
        pb = self.pb
        pb.clearContents()
        if item.kind == "files":
            pb.writeObjects_([NSURL.fileURLWithPath_(str(p)) for p in file_paths or []])
            return
        if item.kind == "image" and item.image_png:
            pb.declareTypes_owner_([NSPasteboardTypePNG, NSPasteboardTypeTIFF], None)
            pb.setData_forType_(_nsdata(item.image_png), NSPasteboardTypePNG)
            tiff = io.BytesIO()
            Image.open(io.BytesIO(item.image_png)).save(tiff, "TIFF")  # many Mac apps prefer TIFF
            pb.setData_forType_(_nsdata(tiff.getvalue()), NSPasteboardTypeTIFF)
            return
        types = [NSPasteboardTypeString]
        if item.html:
            types.append(NSPasteboardTypeHTML)
        if item.rtf:
            types.append(NSPasteboardTypeRTF)
        pb.declareTypes_owner_(types, None)
        pb.setString_forType_(item.text or "", NSPasteboardTypeString)
        if item.html:
            pb.setString_forType_(item.html, NSPasteboardTypeHTML)
        if item.rtf:
            pb.setData_forType_(_nsdata(item.rtf.encode("latin-1", "replace")), NSPasteboardTypeRTF)
