"""Pure logic: turn raw mouse events into "show the drop panel at this edge".

A transfer starts only when ALL of these hold:
* the left button is held (something is being dragged),
* the cursor moved more than ``drag_threshold`` since the press (not a click),
* it reached an outer desktop edge that has a paired device configured.

The panel stays while the cursor is within ``keep_px`` of that edge (so the
user can move along the panel), and hides on release or when the cursor moves
away. Plain cursor movement and clicks at the edge never trigger anything.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from .geometry import Bounds, distance_from_edge, edge_hit


@dataclass
class EdgeEvent:
    kind: str  # "show" | "hide" | "released"
    edge: str = ""
    x: float = 0.0
    y: float = 0.0


@dataclass
class DragEdgeDetector:
    bounds: Bounds
    active_edges: Callable[[], set[str]]
    margin: float = 3
    drag_threshold: float = 12
    keep_px: float = 240
    pressed: bool = False
    dragging: bool = False
    shown: str | None = None
    _start: tuple[float, float] = field(default=(0.0, 0.0))

    def press(self, x: float, y: float) -> list[EdgeEvent]:
        self.pressed, self.dragging, self._start = True, False, (x, y)
        return []

    def release(self, x: float, y: float) -> list[EdgeEvent]:
        out: list[EdgeEvent] = []
        if self.shown:
            out.append(EdgeEvent("released", self.shown, x, y))
        self.pressed = self.dragging = False
        self.shown = None
        return out

    def move(self, x: float, y: float) -> list[EdgeEvent]:
        if not self.pressed:
            return []
        if not self.dragging:
            sx, sy = self._start
            if (x - sx) ** 2 + (y - sy) ** 2 < self.drag_threshold**2:
                return []
            self.dragging = True
        if self.shown:
            if distance_from_edge(x, y, self.bounds, self.shown) > self.keep_px:
                edge, self.shown = self.shown, None
                return [EdgeEvent("hide", edge, x, y)]
            return []
        edge = edge_hit(x, y, self.bounds, self.margin)
        if edge and edge in self.active_edges():
            self.shown = edge
            return [EdgeEvent("show", edge, x, y)]
        return []


def panel_geometry(edge: str, x: float, y: float, b: Bounds, long_side: int = 280, short_side: int = 190) -> tuple[int, int, int, int]:
    """Where the drop panel goes: flush with the edge, centred on the cursor, kept on screen.
    Returns (left, top, width, height) in screen coordinates."""
    if edge in ("left", "right"):
        w, h = short_side, long_side
        top_ = min(max(y - h / 2, b.y0), b.y1 - h)
        left = b.x0 if edge == "left" else b.x1 - w
    else:
        w, h = long_side, short_side
        left = min(max(x - w / 2, b.x0), b.x1 - w)
        top_ = b.y0 if edge == "top" else b.y1 - h
    return int(left), int(top_), int(w), int(h)
