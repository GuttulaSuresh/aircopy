"""AirCopy's motion system, drawn with QPainter.

A ``Scene`` holds short-lived effects driven by real agent events and paints
them for one screen. It is pure drawing code (no windows), so it renders the
same offscreen, which is how previews and tests are made.

Motion rules
* Event-driven only: nothing is drawn or redrawn while idle.
* Short: every effect ends by itself (connect 1.6 s, send 0.7 s, cards a few s).
* One identity: electric blue to violet light on a deep navy glass card.
* Reduced motion: no travelling light or ripples, only fades.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient

BLUE = QColor(79, 140, 255)
VIOLET = QColor(139, 92, 246)
CYAN = QColor(34, 211, 238)
GREEN = QColor(52, 211, 153)
AMBER = QColor(245, 158, 11)
NAVY = QColor(12, 18, 34)
WHITE = QColor(255, 255, 255)
MUTED = QColor(172, 184, 206)

EDGES = ("left", "right", "top", "bottom")


def clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if x < lo else hi if x > hi else x


def ease_out(t: float) -> float:
    t = clamp(t)
    return 1 - (1 - t) ** 3


def ease_in_out(t: float) -> float:
    t = clamp(t)
    return t * t * (3 - 2 * t)


def envelope(t: float, dur: float, fade_in: float = 0.22, fade_out: float = 0.5) -> float:
    """0 -> 1 -> 0 over ``dur`` seconds with eased edges."""
    if t < 0 or t > dur:
        return 0.0
    if t < fade_in:
        return ease_out(t / fade_in)
    if t > dur - fade_out:
        return ease_in_out((dur - t) / fade_out)
    return 1.0


def with_alpha(c: QColor, a: float) -> QColor:
    q = QColor(c)
    q.setAlphaF(clamp(a))
    return q


def mix(a: QColor, b: QColor, t: float) -> QColor:
    t = clamp(t)
    return QColor(
        int(a.red() + (b.red() - a.red()) * t),
        int(a.green() + (b.green() - a.green()) * t),
        int(a.blue() + (b.blue() - a.blue()) * t),
        int(a.alpha() + (b.alpha() - a.alpha()) * t),
    )


# ---- geometry helpers ---------------------------------------------------
def edge_point(edge: str, w: float, h: float, along: float) -> QPointF:
    """Point on an edge; ``along`` is the coordinate along that edge (y for left/right)."""
    return {
        "left": QPointF(0, along),
        "right": QPointF(w, along),
        "top": QPointF(along, 0),
        "bottom": QPointF(along, h),
    }[edge]


def inward(edge: str) -> QPointF:
    return {"left": QPointF(1, 0), "right": QPointF(-1, 0), "top": QPointF(0, 1), "bottom": QPointF(0, -1)}[edge]


def edge_len(edge: str, w: float, h: float) -> float:
    return h if edge in ("left", "right") else w


def along_of(edge: str, pt: QPointF) -> float:
    return pt.y() if edge in ("left", "right") else pt.x()


# ---- effects -------------------------------------------------------------
@dataclass
class Effect:
    t0: float
    dur: float
    key: str = ""
    edge: str | None = None

    def alive(self, now: float) -> bool:
        return now - self.t0 <= self.dur

    def paint(self, p: QPainter, w: float, h: float, now: float, reduced: bool) -> None:  # pragma: no cover - abstract
        raise NotImplementedError


def paint_edge_light(p: QPainter, edge: str, w: float, h: float, center: float, intensity: float, spread: float, warm: bool = False) -> None:
    """The signature glow: a soft oval of light hugging the edge plus a bright core line."""
    if intensity <= 0.003:
        return
    L = edge_len(edge, w, h)
    a, b = (AMBER, QColor(251, 191, 36)) if warm else (BLUE, VIOLET)
    pt = edge_point(edge, w, h, center)
    depth = 90 + 110 * intensity
    half = max(40.0, spread / 2)
    # soft oval glow (radial gradient squashed toward the edge)
    p.save()
    p.translate(pt)
    if edge in ("left", "right"):
        p.scale(depth / half, 1.0)
    else:
        p.scale(1.0, depth / half)
    g = QRadialGradient(QPointF(0, 0), half)
    g.setColorAt(0.0, with_alpha(mix(a, b, 0.5), 0.85 * intensity))
    g.setColorAt(0.4, with_alpha(b, 0.38 * intensity))
    g.setColorAt(1.0, with_alpha(b, 0.0))
    p.setPen(Qt.NoPen)
    p.setBrush(g)
    p.drawEllipse(QPointF(0, 0), half, half)
    p.restore()
    # core line along the edge, brightest in the middle
    lo, hi = max(0.0, center - half), min(L, center + half)
    if hi - lo < 2:
        return
    p0, p1 = edge_point(edge, w, h, lo), edge_point(edge, w, h, hi)
    lg = QLinearGradient(p0, p1)
    lg.setColorAt(0.0, with_alpha(a, 0.0))
    lg.setColorAt(0.3, with_alpha(a, 0.95 * intensity))
    lg.setColorAt(0.5, with_alpha(mix(a, WHITE, 0.35), intensity))
    lg.setColorAt(0.7, with_alpha(b, 0.95 * intensity))
    lg.setColorAt(1.0, with_alpha(b, 0.0))
    pen = QPen(lg, 3.5 + 2.5 * intensity)
    pen.setCapStyle(Qt.RoundCap)
    p.setPen(pen)
    off = inward(edge) * 2.0
    p.drawLine(p0 + off, p1 + off)


@dataclass
class ConnectGlow(Effect):
    """Device connected: light grows along the edge facing it, ripples inward, settles."""

    warm: bool = False

    def paint(self, p, w, h, now, reduced):
        t = now - self.t0
        e = envelope(t, self.dur, 0.25, 0.7)
        L = edge_len(self.edge, w, h)
        grow = 1.0 if reduced else ease_out(t / 0.7)
        paint_edge_light(p, self.edge, w, h, L / 2, e, L * (0.25 + 0.5 * grow), self.warm)
        if reduced:
            return
        # two ripples travelling inward from the edge
        for k, delay in enumerate((0.05, 0.32)):
            u = (t - delay) / 0.9
            if 0 < u < 1:
                r = 40 + 320 * ease_out(u)
                c = edge_point(self.edge, w, h, L / 2)
                pen = QPen(with_alpha(VIOLET if k else BLUE, 0.45 * (1 - u) * e), 2.0)
                p.setPen(pen)
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(c, r, r)


@dataclass
class Stream(Effect):
    """Light travelling between a point on screen and an edge (outgoing or incoming)."""

    start: QPointF = field(default_factory=QPointF)
    outgoing: bool = True
    loop: bool = False  # repeat while a long transfer runs

    def alive(self, now):
        return self.loop or super().alive(now)

    def paint(self, p, w, h, now, reduced):
        t = now - self.t0
        if self.loop:
            t = t % 1.2
        if t > self.dur:
            return
        along = clamp(along_of(self.edge, self.start), 60, edge_len(self.edge, w, h) - 60)
        endpt = edge_point(self.edge, w, h, along)
        a, b = (self.start, endpt) if self.outgoing else (endpt, self.start)
        if reduced:
            paint_edge_light(p, self.edge, w, h, along, envelope(t, self.dur), 260)
            return
        n = inward(self.edge)
        ctrl = QPointF((a.x() + b.x()) / 2, (a.y() + b.y()) / 2) + QPointF(-n.y(), n.x()) * 70
        path = QPainterPath(a)
        path.quadTo(ctrl, b)
        head = ease_in_out(t / (self.dur * 0.85))
        p.setPen(Qt.NoPen)
        for i in range(40):
            u = head - i * 0.018
            if u < 0 or u > 1:
                continue
            pt = path.pointAtPercent(u)
            fade = 1 - i / 40
            col = mix(CYAN if i < 6 else BLUE, VIOLET, i / 40)
            p.setBrush(with_alpha(col, 0.85 * fade))
            r = 1.0 + 3.2 * fade
            p.drawEllipse(pt, r, r)
        hp = path.pointAtPercent(clamp(head))
        g = QRadialGradient(hp, 26)
        g.setColorAt(0, with_alpha(mix(CYAN, WHITE, 0.4), 0.9))
        g.setColorAt(1, with_alpha(BLUE, 0.0))
        p.setBrush(g)
        p.drawEllipse(hp, 26, 26)
        # the edge answers when the light reaches it
        arrive = (t - self.dur * 0.6) if self.outgoing else (self.dur * 0.35 - t)
        if arrive > 0:
            paint_edge_light(p, self.edge, w, h, along, clamp(arrive / 0.25) * envelope(t, self.dur), 300)


@dataclass
class Proximity(Effect):
    """While dragging toward an edge: light gathers where the cursor will meet it."""

    level: float = 0.0
    along: float = 0.0

    def alive(self, now):
        return self.level > 0.01

    def paint(self, p, w, h, now, reduced):
        paint_edge_light(p, self.edge, w, h, self.along, self.level, 140 + 320 * self.level)


@dataclass
class Card(Effect):
    """Glass card: copied / sending / receiving / ready to paste / pasted / warning."""

    title: str = ""
    subtitle: str = ""
    icon: str = "doc"  # doc | check | arrow | warn | link | hand
    progress: float | None = None
    anchor: QPointF | None = None  # card centre; None = near the edge or top centre
    shrink_to_chip: bool = False  # copy animation: compress into a small holding chip
    sticky: bool = False  # stays until cleared (holding)
    done_at: float | None = None

    def alive(self, now):
        if self.sticky and self.done_at is None:
            return True
        end = self.done_at if self.done_at is not None else self.t0 + self.dur
        return now - end <= 0.35

    def finish(self, now, title=None, subtitle=None, icon=None, hold=1.8):
        if title:
            self.title = title
        if subtitle is not None:
            self.subtitle = subtitle
        if icon:
            self.icon = icon
        self.progress = None if self.progress is None else 1.0
        self.sticky = False
        self.done_at = now + hold

    def _opacity(self, now):
        t = now - self.t0
        appear = ease_out(t / 0.22)
        end = self.done_at if self.done_at is not None else (None if self.sticky else self.t0 + self.dur)
        leave = 1.0 if end is None or now < end else 1 - ease_in_out((now - end) / 0.35)
        return clamp(appear * leave)

    def paint(self, p, w, h, now, reduced):
        op = self._opacity(now)
        if op <= 0:
            return
        t = now - self.t0
        cw, ch = 320.0, 78.0 if self.progress is None else 92.0
        if self.anchor is not None:
            c = QPointF(self.anchor)
        elif self.edge:
            along = edge_len(self.edge, w, h) / 2
            c = edge_point(self.edge, w, h, along) + inward(self.edge) * (cw / 2 + 56 if self.edge in ("left", "right") else ch / 2 + 48)
        else:
            c = QPointF(w / 2, 72 + ch / 2)
        scale = 1.0
        if not reduced:
            scale = 0.94 + 0.06 * ease_out(t / 0.22)
        if self.shrink_to_chip and not reduced:
            u = ease_in_out((t - 0.55) / 0.45)
            target = QPointF(w / 2, 40)
            c = QPointF(c.x() + (target.x() - c.x()) * u, c.y() + (target.y() - c.y()) * u)
            scale *= 1.0 - 0.32 * u
        c = QPointF(clamp(c.x(), cw / 2 + 12, w - cw / 2 - 12), clamp(c.y(), ch / 2 + 12, h - ch / 2 - 12))
        p.save()
        p.setOpacity(op)
        p.translate(c)
        p.scale(scale, scale)
        r = QRectF(-cw / 2, -ch / 2, cw, ch)
        # shadow + glass
        p.setPen(Qt.NoPen)
        for i in range(6):
            p.setBrush(with_alpha(QColor(0, 0, 0), 0.05))
            p.drawRoundedRect(r.adjusted(-i * 2, -i * 2 + 6, i * 2, i * 2 + 6), 20 + i, 20 + i)
        p.setBrush(with_alpha(NAVY, 0.9))
        p.setPen(QPen(with_alpha(WHITE, 0.14), 1.0))
        p.drawRoundedRect(r, 18, 18)
        hl = QLinearGradient(r.topLeft(), r.bottomLeft())
        hl.setColorAt(0, with_alpha(WHITE, 0.08))
        hl.setColorAt(0.5, with_alpha(WHITE, 0.0))
        p.setPen(Qt.NoPen)
        p.setBrush(hl)
        p.drawRoundedRect(r, 18, 18)
        # icon
        ic = QPointF(r.left() + 38, r.top() + 39)
        tone = {"check": (GREEN, QColor(16, 185, 129)), "warn": (AMBER, QColor(234, 88, 12))}.get(self.icon, (BLUE, VIOLET))
        ig = QLinearGradient(ic + QPointF(-20, -20), ic + QPointF(20, 20))
        ig.setColorAt(0, tone[0])
        ig.setColorAt(1, tone[1])
        p.setBrush(ig)
        p.drawEllipse(ic, 20, 20)
        draw_glyph(p, self.icon, ic)
        # text
        f = QFont()
        f.setPixelSize(15)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(WHITE)
        p.drawText(QRectF(r.left() + 70, r.top() + 16, cw - 86, 22), Qt.AlignLeft | Qt.AlignVCenter, elide(self.title, 34))
        f.setPixelSize(12)
        f.setWeight(QFont.Normal)
        p.setFont(f)
        p.setPen(MUTED)
        p.drawText(QRectF(r.left() + 70, r.top() + 39, cw - 86, 20), Qt.AlignLeft | Qt.AlignVCenter, elide(self.subtitle, 44))
        if self.progress is not None:
            track = QRectF(r.left() + 70, r.top() + 68, cw - 92, 5)
            p.setPen(Qt.NoPen)
            p.setBrush(with_alpha(WHITE, 0.12))
            p.drawRoundedRect(track, 2.5, 2.5)
            bar = QRectF(track.left(), track.top(), track.width() * clamp(self.progress), track.height())
            bg = QLinearGradient(bar.topLeft(), bar.topRight())
            bg.setColorAt(0, BLUE)
            bg.setColorAt(1, VIOLET)
            p.setBrush(bg)
            p.drawRoundedRect(bar, 2.5, 2.5)
        p.restore()


@dataclass
class Indicator(Effect):
    """Subtle 'connected' mark that stays at the edge facing a connected device."""

    fading: float | None = None  # disconnect: fade out from this time

    def alive(self, now):
        return self.fading is None or now - self.fading < 1.2

    def paint(self, p, w, h, now, reduced):
        a = 0.42
        if self.fading is not None:
            a *= 1 - ease_in_out((now - self.fading) / 1.2)
        else:
            a *= ease_out((now - self.t0) / 0.6)
        L = edge_len(self.edge, w, h)
        p0, p1 = edge_point(self.edge, w, h, L * 0.4), edge_point(self.edge, w, h, L * 0.6)
        lg = QLinearGradient(p0, p1)
        lg.setColorAt(0, with_alpha(BLUE, 0))
        lg.setColorAt(0.5, with_alpha(mix(BLUE, VIOLET, 0.5), a))
        lg.setColorAt(1, with_alpha(VIOLET, 0))
        pen = QPen(lg, 3.0)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        off = inward(self.edge) * 1.5
        p.drawLine(p0 + off, p1 + off)


def draw_glyph(p: QPainter, icon: str, c: QPointF) -> None:
    pen = QPen(WHITE, 2.4)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    x, y = c.x(), c.y()
    if icon == "check":
        path = QPainterPath(QPointF(x - 8, y + 0.5))
        path.lineTo(x - 2.5, y + 6)
        path.lineTo(x + 8.5, y - 6)
        p.drawPath(path)
    elif icon == "warn":
        p.drawLine(QPointF(x, y - 8), QPointF(x, y + 2))
        p.drawPoint(QPointF(x, y + 7))
    elif icon == "arrow":
        p.drawLine(QPointF(x - 8, y), QPointF(x + 7, y))
        p.drawLine(QPointF(x + 2, y - 5), QPointF(x + 7, y))
        p.drawLine(QPointF(x + 2, y + 5), QPointF(x + 7, y))
    elif icon == "link":
        p.drawRoundedRect(QRectF(x - 10, y - 4, 10, 8), 4, 4)
        p.drawRoundedRect(QRectF(x, y - 4, 10, 8), 4, 4)
    elif icon == "hand":
        p.drawEllipse(QPointF(x, y + 2), 6, 6)
        p.drawLine(QPointF(x - 3, y - 4), QPointF(x - 3, y - 9))
        p.drawLine(QPointF(x + 1, y - 4), QPointF(x + 1, y - 10))
        p.drawLine(QPointF(x + 5, y - 3), QPointF(x + 5, y - 8))
    else:  # doc
        p.drawRoundedRect(QRectF(x - 6, y - 8, 12, 16), 2, 2)
        p.drawLine(QPointF(x - 3, y - 3), QPointF(x + 3, y - 3))
        p.drawLine(QPointF(x - 3, y + 1), QPointF(x + 3, y + 1))


def elide(s: str, n: int) -> str:
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def fmt_bytes(n: int) -> str:
    n = int(n or 0)
    if n < 1024:
        return f"{n} B"
    if n < 1024**2:
        return f"{n / 1024:.1f} KB"
    if n < 1024**3:
        return f"{n / 1024**2:.1f} MB"
    return f"{n / 1024**3:.2f} GB"


# ---- the scene -------------------------------------------------------------
class Scene:
    """All effects for one screen. ``edges`` = the outer desktop edges this screen touches."""

    def __init__(self, edges: set[str] | None = None, reduced_motion: bool = False):
        self.edges = set(edges if edges is not None else EDGES)
        self.reduced = reduced_motion
        self.effects: list[Effect] = []

    # -- bookkeeping
    def _find(self, cls, key: str):
        for e in self.effects:
            if isinstance(e, cls) and e.key == key:
                return e
        return None

    def _drop(self, cls, key: str | None = None, edge: str | None = None):
        self.effects = [e for e in self.effects if not (isinstance(e, cls) and (key is None or e.key == key) and (edge is None or e.edge == edge))]

    def busy(self, now: float) -> bool:
        """True while something is moving (the window then repaints at 60 fps)."""
        return any(not isinstance(e, Indicator) or e.fading is not None for e in self.effects if e.alive(now))

    def visible(self, now: float) -> bool:
        return any(e.alive(now) for e in self.effects)

    def _mine(self, edge: str | None) -> bool:
        return edge is None or edge in self.edges

    # -- commands (the shell protocol) -------------------------------------
    def handle(self, cmd: str, args: dict, now: float, cursor: QPointF | None = None, size: tuple[float, float] = (1440, 900)) -> None:
        w, h = size
        edge = args.get("edge")
        cur = cursor or QPointF(w / 2, h / 2)
        if cmd == "connect":
            if edge and edge in self.edges:
                self._drop(ConnectGlow, edge=edge)
                self.effects.append(ConnectGlow(now, 1.6, key=args.get("device", ""), edge=edge))
                self._drop(Indicator, edge=edge)
                self.effects.append(Indicator(now, 0, key=args.get("device", ""), edge=edge))
            if self._mine(edge) and (edge or self._primary()):
                self.effects.append(Card(now, 2.6, key="connect", edge=edge if edge in self.edges else None, title=f"Connected to {args.get('name', 'device')}", subtitle="Ready to send and receive", icon="link"))
        elif cmd == "disconnect":
            for ind in self.effects:
                if isinstance(ind, Indicator) and ind.key == args.get("device", "") and ind.fading is None:
                    ind.fading = now
            if self._primary():
                self.effects.append(Card(now, 2.2, key="disconnect", title=f"{args.get('name', 'Device')} disconnected", subtitle="Transfers resume when it's back", icon="warn"))
        elif cmd == "proximity":
            if edge in self.edges:
                pr = self._find(Proximity, "drag")
                if pr is None or pr.edge != edge:
                    self._drop(Proximity)
                    pr = Proximity(now, 0, key="drag", edge=edge)
                    self.effects.append(pr)
                target = clamp(float(args.get("level", 0)))
                pr.level = pr.level + (target - pr.level) * 0.5  # smooth, no flicker
                pr.along = float(args.get("along", along_of(edge, cur)))
            else:
                self._drop(Proximity)
        elif cmd == "proximity_end":
            self._drop(Proximity)
        elif cmd == "send":
            self._drop(Proximity)
            anchor, start = self._transfer_points(edge, w, h, cur)
            if edge in self.edges:
                self.effects.append(Stream(now, 0.8, key=args.get("offer_id", ""), edge=edge, start=start, outgoing=True, loop=bool(args.get("big"))))
            if self._mine(edge) and (edge in self.edges or self._primary()):
                self.effects.append(
                    Card(now, 30, key=args.get("offer_id", ""), anchor=anchor, edge=edge if edge in self.edges else None, title=f"Sending to {args.get('to', 'device')}", subtitle=self._sub(args), icon="arrow", progress=0.0 if args.get("big") else None, sticky=True)
                )
        elif cmd == "receive":
            anchor, start = self._transfer_points(edge, w, h, None)
            if edge in self.edges:
                self.effects.append(ConnectGlow(now, 1.1, key="rx", edge=edge))
                self.effects.append(Stream(now, 0.8, key=args.get("offer_id", ""), edge=edge, start=start, outgoing=False, loop=bool(args.get("big"))))
            if self._mine(edge) and (edge in self.edges or self._primary()):
                self.effects.append(
                    Card(now, 30, key=args.get("offer_id", ""), anchor=anchor, edge=edge if edge in self.edges else None, title=f"Receiving from {args.get('source', 'device')}", subtitle=self._sub(args), icon="arrow", progress=0.0 if args.get("big") else None, sticky=True)
                )
        elif cmd == "progress":
            c = self._find(Card, args.get("offer_id", ""))
            if c and args.get("total"):
                c.progress = clamp(args.get("done", 0) / args["total"])
                c.subtitle = f"{fmt_bytes(args.get('done', 0))} of {fmt_bytes(args['total'])}"
        elif cmd in ("sent", "arrived"):
            key = args.get("offer_id", "")
            for s in self.effects:
                if isinstance(s, Stream) and s.key == key:
                    s.loop = False
                    s.dur = min(s.dur, max(0.0, now - s.t0))
            c = self._find(Card, key)
            if cmd == "sent":
                title, sub = f"Sent to {args.get('to', 'device')}", args.get("summary", "")
            elif args.get("pasted"):
                title, sub = "Pasted", f"From {args.get('source', 'device')}"
            else:
                title = "Ready to paste"
                sub = args.get("detail") or f"{args.get('summary', '')} from {args.get('source', 'device')}"
            if c:
                c.finish(now, title, sub, "check")
            elif self._primary():
                n = Card(now, 2.4, key=key, title=title, subtitle=sub, icon="check")
                self.effects.append(n)
        elif cmd == "copied":
            self._drop(Card, key="holding")
            if self._primary():
                self.effects.append(Card(now, 3600, key="holding", anchor=QPointF(cur) + QPointF(0, -70), title="Copied", subtitle=args.get("detail", ""), icon="doc", shrink_to_chip=True, sticky=True))
        elif cmd == "incoming":
            if edge in self.edges:
                self.effects.append(ConnectGlow(now, 1.4, key="incoming", edge=edge))
            if self._primary() or edge in self.edges:
                self._drop(Card, key="incoming")
                self.effects.append(Card(now, 3600, key="incoming", edge=edge if edge in self.edges else None, title=f"{args.get('summary', 'Content')}", subtitle=f"From {args.get('source', 'device')}: open your hand to drop", icon="hand", sticky=True))
        elif cmd == "clear":
            for k in ("holding", "incoming"):
                c = self._find(Card, k)
                if c:
                    c.finish(now, hold=0.0)
        elif cmd == "warn":
            if edge in self.edges:
                self.effects.append(ConnectGlow(now, 1.2, key="warn", edge=edge, warm=True))
            if self._primary() or edge in self.edges:
                self.effects.append(Card(now, 3.2, key="warn", edge=edge if edge in self.edges else None, title=args.get("title", "Something went wrong"), subtitle=args.get("message", ""), icon="warn"))
        elif cmd == "gesture":
            if self._primary():
                self._drop(Card, key="gesture")
                self.effects.append(Card(now, 0.9, key="gesture", anchor=QPointF(w / 2, h - 70), title=args.get("label", "Gesture"), subtitle="", icon="hand"))
        self.effects = [e for e in self.effects if e.alive(now)]

    def _transfer_points(self, edge, w, h, cur):
        """Card centre and the point where the light leaves/enters it, along the transfer edge."""
        if edge not in self.edges:
            return None, QPointF(w / 2, h / 2)
        L = edge_len(edge, w, h)
        along = clamp(along_of(edge, cur) if cur is not None else L / 2, 90, L - 90)
        depth = 380 if edge in ("left", "right") else 240
        anchor = edge_point(edge, w, h, along) + inward(edge) * depth
        start = edge_point(edge, w, h, along) + inward(edge) * (depth - (170 if edge in ("left", "right") else 56))
        return anchor, start

    def _primary(self) -> bool:
        return getattr(self, "primary", True)

    @staticmethod
    def _sub(args: dict) -> str:
        parts = [args.get("summary", "")]
        if args.get("total"):
            parts.append(fmt_bytes(args["total"]))
        return " · ".join(x for x in parts if x)

    # -- drawing -----------------------------------------------------------
    def paint(self, p: QPainter, w: float, h: float, now: float) -> None:
        p.setRenderHint(QPainter.Antialiasing)
        order = (Indicator, ConnectGlow, Proximity, Stream, Card)
        for cls in order:
            for e in self.effects:
                if type(e) is cls and e.alive(now):
                    e.paint(p, w, h, now, self.reduced)
        self.effects = [e for e in self.effects if e.alive(now)]
