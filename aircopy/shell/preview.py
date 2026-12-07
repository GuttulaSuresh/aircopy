"""Render the motion system offscreen: two laptops side by side, one scripted
transfer. Uses the same Scene code the shell runs, fed the same commands.

    python -m aircopy.shell.preview out_dir [--reduced]

Writes keyframe PNGs and frame_XXXX.png (30 fps) for making a video.
"""
from __future__ import annotations

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient  # noqa: E402

from .scene import Scene  # noqa: E402

W, H = 1280, 800  # each laptop screen
FPS = 30
DURATION = 7.0


def wallpaper(p: QPainter, w: int, h: int, mac: bool) -> None:
    g = QLinearGradient(0, 0, w, h)
    if mac:
        g.setColorAt(0, QColor(40, 26, 78))
        g.setColorAt(1, QColor(14, 18, 44))
    else:
        g.setColorAt(0, QColor(10, 30, 70))
        g.setColorAt(1, QColor(6, 14, 36))
    p.fillRect(QRectF(0, 0, w, h), g)
    rg = QRadialGradient(QPointF(w * (0.3 if mac else 0.7), h * 0.75), w * 0.6)
    rg.setColorAt(0, QColor(110, 70, 200, 70) if mac else QColor(40, 110, 230, 80))
    rg.setColorAt(1, QColor(0, 0, 0, 0))
    p.fillRect(QRectF(0, 0, w, h), rg)
    # a plain window, so the overlay is seen over real-looking content
    win = QRectF(w * 0.12, h * 0.16, w * 0.5, h * 0.52)
    p.setPen(QPen(QColor(255, 255, 255, 30), 1))
    p.setBrush(QColor(22, 28, 48, 235))
    p.drawRoundedRect(win, 12, 12)
    p.setBrush(QColor(255, 255, 255, 18))
    p.setPen(Qt.NoPen)
    for i in range(5):
        p.drawRoundedRect(QRectF(win.left() + 28, win.top() + 60 + i * 44, win.width() * (0.75 - i * 0.08), 14), 7, 7)
    f = QFont()
    f.setPixelSize(13)
    p.setFont(f)
    p.setPen(QColor(255, 255, 255, 150))
    p.drawText(QRectF(win.left() + 20, win.top() + 14, 300, 20), "Q3 launch notes" if mac else "Documents")


def cursor(p: QPainter, pt: QPointF) -> None:
    path = QPainterPath(pt)
    for dx, dy in ((0, 22), (6, 16.5), (10.5, 26), (14, 24.5), (9.6, 15.2), (17, 15.2)):
        path.lineTo(pt + QPointF(dx, dy))
    path.closeSubpath()
    p.setPen(QPen(QColor(0, 0, 0), 1.4))
    p.setBrush(QColor(255, 255, 255))
    p.drawPath(path)


def drag_chip(p: QPainter, pt: QPointF) -> None:
    r = QRectF(pt.x() + 14, pt.y() + 18, 46, 54)
    p.setPen(QPen(QColor(255, 255, 255, 160), 1))
    p.setBrush(QColor(79, 140, 255, 200))
    p.drawRoundedRect(r, 6, 6)
    p.setBrush(QColor(139, 92, 246, 220))
    p.drawRoundedRect(r.translated(6, -6), 6, 6)


def timeline(mac: Scene, win: Scene):
    """(time, scene, command, args, cursor) — what the agents send during one transfer."""
    ev = [
        (0.15, mac, "connect", {"edge": "right", "name": "Windows Laptop", "device": "win"}),
        (0.15, win, "connect", {"edge": "left", "name": "MacBook Pro", "device": "mac"}),
    ]
    for i in range(16):  # dragging toward the right edge
        t = 2.6 + i * 0.05
        x = 880 + i * 25
        ev.append((t, mac, "proximity", {"edge": "right", "level": max(0.0, 1 - (W - x) / 300), "along": 420}))
    meta = {"summary": "3 items", "total": 13_002_342}
    ev += [
        (3.45, mac, "send", {"edge": "right", "to": "Windows Laptop", "offer_id": "o1", **meta}),
        (3.55, win, "receive", {"edge": "left", "source": "MacBook Pro", "offer_id": "o1", **meta}),
        (4.35, mac, "sent", {"to": "Windows Laptop", "offer_id": "o1", "summary": "3 items, 12.4 MB"}),
        (4.4, win, "arrived", {"source": "MacBook Pro", "offer_id": "o1", "detail": "3 items received"}),
    ]
    return sorted(ev, key=lambda e: e[0])


def mac_cursor(t: float) -> QPointF | None:
    if t < 2.2:
        return QPointF(640, 470)
    if t < 2.6:
        u = (t - 2.2) / 0.4
        return QPointF(640 + 240 * u, 470 - 50 * u)
    if t < 3.45:
        u = min(1.0, (t - 2.6) / 0.8)
        return QPointF(880 + (W - 30 - 880) * u, 420)
    return None  # released on the drop card


def render(out: str, reduced: bool = False) -> list[str]:
    app = QGuiApplication.instance() or QGuiApplication(sys.argv)  # noqa: F841
    os.makedirs(out, exist_ok=True)
    mac, win = Scene({"left", "right", "top", "bottom"}, reduced), Scene({"left", "right", "top", "bottom"}, reduced)
    events = timeline(mac, win)
    keys = {0.55: "1-connected", 3.2: "2-drag-to-edge", 3.75: "3-transfer", 4.9: "4-ready-to-paste"}
    written = []
    n = int(DURATION * FPS)
    ei = 0
    pad, gap, top = 40, 60, 90
    for f in range(n + 1):
        t = f / FPS
        while ei < len(events) and events[ei][0] <= t:
            _, sc, cmd, args = events[ei]
            cur = mac_cursor(events[ei][0]) if sc is mac else None
            sc.handle(cmd, args, events[ei][0], cursor=cur or QPointF(W - 40, 420), size=(W, H))
            ei += 1
        img = QImage(pad * 2 + W * 2 + gap, top + H + 70, QImage.Format_ARGB32_Premultiplied)
        img.fill(QColor(6, 9, 20))
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        for i, (sc, label, is_mac) in enumerate(((mac, "MacBook Pro", True), (win, "Windows Laptop", False))):
            x0 = pad + i * (W + gap)
            p.save()
            p.translate(x0, top)
            p.setClipRect(QRectF(0, 0, W, H))
            wallpaper(p, W, H, is_mac)
            sc.paint(p, W, H, t)
            if is_mac and mac_cursor(t):
                c = mac_cursor(t)
                if 2.2 <= t < 3.45:
                    drag_chip(p, c)
                cursor(p, c)
            p.restore()
            p.setPen(QPen(QColor(255, 255, 255, 40), 2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(x0 - 1, top - 1, W + 2, H + 2), 10, 10)
            fnt = QFont()
            fnt.setPixelSize(22)
            fnt.setWeight(QFont.DemiBold)
            p.setFont(fnt)
            p.setPen(QColor(230, 236, 248))
            p.drawText(QRectF(x0, 30, W, 40), Qt.AlignCenter, label)
        fnt = QFont()
        fnt.setPixelSize(15)
        p.setFont(fnt)
        p.setPen(QColor(150, 164, 190))
        p.drawText(QRectF(0, top + H + 22, img.width(), 30), Qt.AlignCenter, f"AirCopy motion preview  {t:4.1f} s{'  (reduced motion)' if reduced else ''}")
        p.end()
        path = os.path.join(out, f"frame_{f:04d}.png")
        img.save(path)
        for kt, name in keys.items():
            if abs(t - kt) < 0.5 / FPS:
                kp = os.path.join(out, f"key_{name}.png")
                img.save(kp)
                written.append(kp)
    return written


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "preview"
    print("\n".join(render(out, reduced="--reduced" in sys.argv)))
