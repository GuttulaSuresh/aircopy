"""Screen geometry: the bounds of the whole desktop and which edge a point touches.

Coordinates are those the mouse hook reports (pynput):
* Windows: physical pixels across the virtual desktop (we make the process
  per-monitor DPI aware first, so hook and screen metrics agree).
* macOS: points, origin at the top-left of the main display (Quartz global
  display coordinates).
Only the outer edges of the combined desktop count, so moving between two
monitors of one laptop never triggers a transfer.
"""
from __future__ import annotations

import ctypes
import logging
import sys
from dataclasses import dataclass

log = logging.getLogger("aircopy.edge")


@dataclass(frozen=True)
class Bounds:
    x0: float
    y0: float
    x1: float  # exclusive right edge
    y1: float  # exclusive bottom edge

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0


def edge_hit(x: float, y: float, b: Bounds, margin: float) -> str | None:
    """Which outer edge (x, y) is touching, if any. Left/right win at corners."""
    if x <= b.x0 + margin:
        return "left"
    if x >= b.x1 - 1 - margin:
        return "right"
    if y <= b.y0 + margin:
        return "top"
    if y >= b.y1 - 1 - margin:
        return "bottom"
    return None


def distance_from_edge(x: float, y: float, b: Bounds, edge: str) -> float:
    return {"left": x - b.x0, "right": (b.x1 - 1) - x, "top": y - b.y0, "bottom": (b.y1 - 1) - y}[edge]


def make_dpi_aware() -> None:
    """Windows: report and receive physical pixels everywhere in this process."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor aware
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def virtual_screen() -> Bounds:
    if sys.platform == "win32":
        u = ctypes.windll.user32
        x, y, w, h = (u.GetSystemMetrics(i) for i in (76, 77, 78, 79))  # SM_[XY]VIRTUALSCREEN, SM_C[XY]VIRTUALSCREEN
        return Bounds(x, y, x + w, y + h)
    if sys.platform == "darwin":
        import Quartz  # type: ignore[import-not-found]  (installed with pynput)

        err, ids, count = Quartz.CGGetActiveDisplayList(16, None, None)
        rects = [Quartz.CGDisplayBounds(i) for i in ids[:count]]
        xs0 = [r.origin.x for r in rects]
        ys0 = [r.origin.y for r in rects]
        xs1 = [r.origin.x + r.size.width for r in rects]
        ys1 = [r.origin.y + r.size.height for r in rects]
        return Bounds(min(xs0), min(ys0), max(xs1), max(ys1))
    # Linux / X11: ask Tk once (called from the main thread at start-up)
    try:
        import tkinter

        r = tkinter.Tk()
        r.withdraw()
        b = Bounds(0, 0, r.winfo_screenwidth(), r.winfo_screenheight())
        r.destroy()
        return b
    except Exception as exc:
        log.warning("could not read screen size: %s", exc)
        return Bounds(0, 0, 1920, 1080)
