"""Platform-neutral clipboard content model."""
from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

_URL = re.compile(r"^(?:https?|ftp)://\S+$", re.I)
_CODE_HINTS = re.compile(r"(?m)^\s*(?:def |class |import |from \S+ import|function |const |let |var |#include|public |package |fn |SELECT |<\w+[^>]*>)|[{};]\s*$")


@dataclass
class FileEntry:
    rel_path: str  # POSIX-style path relative to the transfer root, e.g. "Photos/a.jpg"
    size: int
    src_path: str | None = None  # absolute path on the *source* device (never sent)

    def to_meta(self) -> dict:
        return {"rel_path": self.rel_path, "size": self.size}


@dataclass
class ClipItem:
    kind: str  # "text" | "url" | "code" | "rich_text" | "image" | "files"
    text: str | None = None
    html: str | None = None
    rtf: str | None = None
    image_png: bytes | None = None
    files: list[FileEntry] = field(default_factory=list)

    # ---- construction --------------------------------------------------
    @classmethod
    def from_text(cls, text: str, html: str | None = None, rtf: str | None = None) -> "ClipItem":
        if html or rtf:
            kind = "rich_text"
        elif _URL.match(text.strip()):
            kind = "url"
        elif "\n" in text and _CODE_HINTS.search(text):
            kind = "code"
        else:
            kind = "text"
        return cls(kind=kind, text=text, html=html, rtf=rtf)

    @classmethod
    def from_paths(cls, paths: list[str], max_bytes: int | None = None) -> "ClipItem":
        entries: list[FileEntry] = []
        total = 0
        for p in paths:
            root = Path(p)
            if root.is_dir():
                for dirpath, _dirs, names in os.walk(root):
                    for n in names:
                        fp = Path(dirpath) / n
                        if fp.is_symlink() or not fp.is_file():
                            continue
                        rel = PurePosixPath(root.name, *fp.relative_to(root).parts)
                        entries.append(FileEntry(str(rel), fp.stat().st_size, str(fp)))
                        total += entries[-1].size
            elif root.is_file():
                entries.append(FileEntry(root.name, root.stat().st_size, str(root)))
                total += entries[-1].size
            if max_bytes and total > max_bytes:
                raise ValueError(f"selection is larger than the {max_bytes // (1024 * 1024)} MB transfer limit")
        return cls(kind="files", files=entries)

    # ---- descriptors ---------------------------------------------------
    @property
    def size(self) -> int:
        if self.kind == "files":
            return sum(f.size for f in self.files)
        n = len((self.text or "").encode())
        n += len((self.html or "").encode()) + len((self.rtf or "").encode())
        n += len(self.image_png or b"")
        return n

    def digest(self) -> str:
        h = hashlib.sha256(self.kind.encode())
        for part in (self.text, self.html, self.rtf):
            h.update(b"\0" + (part or "").encode())
        h.update(self.image_png or b"")
        for f in self.files:
            h.update(f"{f.rel_path}:{f.size}".encode())
        return h.hexdigest()[:16]

    def summary(self) -> str:
        if self.kind == "image":
            return "Image"
        if self.kind == "files":
            tops = sorted({f.rel_path.split("/")[0] for f in self.files})
            if len(tops) == 1:
                return tops[0] + (f" ({len(self.files)} files)" if len(self.files) > 1 else "")
            return f"{len(tops)} items ({len(self.files)} files)"
        t = " ".join((self.text or "").split())
        return (t[:70] + "…") if len(t) > 70 else t

    def to_meta(self) -> dict:
        return {
            "kind": self.kind,
            "size": self.size,
            "summary": self.summary(),
            "digest": self.digest(),
            "has_html": bool(self.html),
            "has_rtf": bool(self.rtf),
            "file_count": len(self.files),
        }


def safe_rel_path(rel: str) -> PurePosixPath:
    """Reject absolute paths, drive letters and '..' from a remote peer."""
    p = PurePosixPath(rel.replace("\\", "/"))
    if not p.parts or str(p) == ".":
        raise ValueError("empty path from peer")
    if p.is_absolute() or any(part in ("..", "") for part in p.parts) or ":" in p.parts[0]:
        raise ValueError(f"unsafe path from peer: {rel!r}")
    return p
