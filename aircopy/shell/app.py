"""The shell process: tray icon + edge-glow overlays + drop card (Qt).

Runs in its own process because Qt must own a main thread (macOS) and so a UI
hiccup can never stall transfers. Talks to the agent over two queues:

    cmd_q  agent -> shell   (command, args)   see Scene.handle + "drop_show",
                                              "drop_hide", "tray", "quit"
    evt_q  shell -> agent   ("ready", info) | ("drop", edge, kind, data) |
                            ("tray", action, arg) | ("error", message)

Windows are transparent, always on top, never take focus, and the overlays
let every click through. Nothing repaints while idle: the 60 fps timer runs
only while an effect is moving.
"""
from __future__ import annotations

import ctypes
import os
import queue
import sys
import tempfile
import time


def reduced_motion() -> bool:
    try:
        if sys.platform == "win32":
            enabled = ctypes.c_bool(True)
            ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0)  # SPI_GETCLIENTAREAANIMATION
            return not enabled.value
        if sys.platform == "darwin":
            from AppKit import NSWorkspace  # type: ignore[import-not-found]

            return bool(NSWorkspace.sharedWorkspace().accessibilityDisplayShouldReduceMotion())
    except Exception:
        pass
    return False


def run_shell(cmd_q, evt_q, opts: dict) -> None:  # pragma: no cover - needs a desktop session
    try:
        from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
        from PySide6.QtGui import QColor, QCursor, QFont, QGuiApplication, QIcon, QLinearGradient, QPainter, QPen, QPixmap
        from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon, QWidget
    except Exception as exc:
        evt_q.put(("error", f"Qt unavailable: {exc}"))
        return
    from .scene import BLUE, NAVY, VIOLET, WHITE, MUTED, Scene, with_alpha

    if sys.platform == "win32":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass
    app = QApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("AirCopy")
    if sys.platform == "darwin":
        try:  # menu-bar app: no Dock icon
            from AppKit import NSApplication  # type: ignore[import-not-found]

            NSApplication.sharedApplication().setActivationPolicy_(1)
        except Exception:
            pass
    reduced = reduced_motion() or bool(opts.get("reduced_motion"))
    effects_on = bool(opts.get("effects", True))

    def mac_join_all_spaces(widget) -> None:
        if sys.platform != "darwin":
            return
        try:
            import objc  # type: ignore[import-not-found]

            view = objc.objc_object(c_void_p=int(widget.winId()))
            win = view.window()
            # canJoinAllSpaces | stationary | ignoresCycle | fullScreenAuxiliary
            win.setCollectionBehavior_((1 << 0) | (1 << 4) | (1 << 6) | (1 << 8))
            win.setLevel_(25)  # NSStatusWindowLevel: above normal and full-screen windows
            win.setIgnoresMouseEvents_(bool(widget.property("clickThrough")))
        except Exception:
            pass

    # ---- overlays, one per screen --------------------------------------
    class Overlay(QWidget):
        def __init__(self, screen, edges: set[str], primary: bool):
            super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
            self.setAttribute(Qt.WA_TranslucentBackground)
            self.setAttribute(Qt.WA_ShowWithoutActivating)
            self.setAttribute(Qt.WA_TransparentForMouseEvents)
            self.setProperty("clickThrough", True)
            self.screen_ = screen
            self.scene = Scene(edges, reduced)
            self.scene.primary = primary
            self.timer = QTimer(self)
            self.timer.setInterval(16)
            self.timer.timeout.connect(self.tick)
            self.setGeometry(screen.geometry())
            self._joined = False

        def local_cursor(self) -> QPointF:
            g = self.screen_.geometry()
            c = QCursor.pos()
            return QPointF(c.x() - g.x(), c.y() - g.y())

        def handle(self, cmd: str, args: dict) -> None:
            now = time.monotonic()
            self.scene.handle(cmd, args, now, cursor=self.local_cursor(), size=(self.width(), self.height()))
            self.tick()

        def tick(self) -> None:
            now = time.monotonic()
            if self.scene.visible(now):
                if not self.isVisible():
                    self.setGeometry(self.screen_.geometry())
                    self.show()
                    if not self._joined:
                        mac_join_all_spaces(self)
                        self._joined = True
                self.update()
                if self.scene.busy(now):
                    if not self.timer.isActive():
                        self.timer.start()
                else:
                    self.timer.stop()  # only the static connected mark remains: no more repaints
            else:
                self.timer.stop()
                if self.isVisible():
                    self.hide()

        def paintEvent(self, _e):
            p = QPainter(self)
            p.setCompositionMode(QPainter.CompositionMode_Clear)
            p.fillRect(self.rect(), Qt.transparent)
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
            self.scene.paint(p, self.width(), self.height(), time.monotonic())
            p.end()

    def build_overlays() -> list:
        screens = QGuiApplication.screens()
        if not screens:
            return []
        vx0 = min(s.geometry().left() for s in screens)
        vy0 = min(s.geometry().top() for s in screens)
        vx1 = max(s.geometry().right() for s in screens)
        vy1 = max(s.geometry().bottom() for s in screens)
        out = []
        for s in screens:
            g = s.geometry()
            edges = {e for e, ok in (("left", g.left() == vx0), ("right", g.right() == vx1), ("top", g.top() == vy0), ("bottom", g.bottom() == vy1)) if ok}
            out.append(Overlay(s, edges, s == QGuiApplication.primaryScreen()))
        return out

    overlays = build_overlays()

    # ---- drop card ---------------------------------------------------------
    class DropCard(QWidget):
        W, H = 300, 132

        def __init__(self):
            super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus)
            self.setAttribute(Qt.WA_TranslucentBackground)
            self.setAttribute(Qt.WA_ShowWithoutActivating)
            self.setAcceptDrops(True)
            self.edge, self.device, self.hot, self.state = "", "", False, "idle"
            self.resize(self.W, self.H)
            self.hide_timer = QTimer(self)
            self.hide_timer.setSingleShot(True)
            self.hide_timer.timeout.connect(self._hide)
            self._joined = False

        def show_at(self, edge: str, device: str) -> None:
            self.edge, self.device, self.hot, self.state = edge, device, False, "idle"
            self.hide_timer.stop()
            c = QCursor.pos()
            scr = QGuiApplication.screenAt(c) or QGuiApplication.primaryScreen()
            g = scr.geometry()
            if edge in ("left", "right"):
                x = g.left() if edge == "left" else g.right() - self.W + 1
                y = min(max(c.y() - self.H // 2, g.top()), g.bottom() - self.H)
            else:
                x = min(max(c.x() - self.W // 2, g.left()), g.right() - self.W)
                y = g.top() if edge == "top" else g.bottom() - self.H + 1
            self.move(x, y)
            self.show()
            self.raise_()
            if not self._joined:
                mac_join_all_spaces(self)
                self._joined = True
            self.update()

        def hide_soon(self) -> None:
            if self.state != "sent":
                self.hide_timer.start(600)  # the drop can land just after the mouse-up

        def _hide(self):
            if self.state != "dropped":
                self.hide()
            self.state = "idle"

        def dragEnterEvent(self, e):
            md = e.mimeData()
            if md.hasUrls() or md.hasText() or md.hasImage():
                self.hot = True
                self.hide_timer.stop()
                e.acceptProposedAction()
                self.update()

        def dragLeaveEvent(self, _e):
            self.hot = False
            self.update()

        def dropEvent(self, e):
            md = e.mimeData()
            files = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
            if files:
                evt_q.put(("drop", self.edge, "files", files))
            elif md.hasImage():
                img = md.imageData()
                path = os.path.join(tempfile.mkdtemp(prefix="aircopy-"), "Image.png")
                img.save(path, "PNG")
                evt_q.put(("drop", self.edge, "files", [path]))
            elif md.hasText():
                evt_q.put(("drop", self.edge, "text", md.text()))
            else:
                return
            e.acceptProposedAction()
            self.state = "dropped"
            self.update()
            self.hide_timer.start(900)

        def paintEvent(self, _e):
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            r = QRectF(8, 8, self.W - 16, self.H - 16)
            p.setPen(QPen(with_alpha(VIOLET if self.hot else BLUE, 0.9 if self.hot else 0.55), 2.0 if self.hot else 1.2))
            p.setBrush(with_alpha(NAVY, 0.93))
            p.drawRoundedRect(r, 20, 20)
            g = QLinearGradient(r.topLeft(), r.topRight())
            g.setColorAt(0, with_alpha(BLUE, 0.22 if self.hot else 0.1))
            g.setColorAt(1, with_alpha(VIOLET, 0.22 if self.hot else 0.1))
            p.setPen(Qt.NoPen)
            p.setBrush(g)
            p.drawRoundedRect(r, 20, 20)
            arrow = {"left": "←", "right": "→", "top": "↑", "bottom": "↓"}.get(self.edge, "")
            title = "Sending…" if self.state == "dropped" else ("Release to send" if self.hot else f"Drop here {arrow}")
            f = QFont()
            f.setPixelSize(17)
            f.setWeight(QFont.DemiBold)
            p.setFont(f)
            p.setPen(WHITE)
            p.drawText(QRectF(r.left(), r.top() + 26, r.width(), 26), Qt.AlignCenter, title)
            f.setPixelSize(13)
            f.setWeight(QFont.Normal)
            p.setFont(f)
            p.setPen(MUTED)
            p.drawText(QRectF(r.left() + 12, r.top() + 58, r.width() - 24, 22), Qt.AlignCenter, f"to {self.device}")
            p.end()

    drop = DropCard()

    # ---- tray ----------------------------------------------------------------
    def make_icon(color_dot: QColor | None = None) -> QIcon:
        pm = QPixmap(64, 64)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        g = QLinearGradient(0, 0, 64, 64)
        g.setColorAt(0, BLUE)
        g.setColorAt(1, VIOLET)
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawRoundedRect(QRectF(6, 6, 52, 52), 16, 16)
        pen = QPen(WHITE, 5)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(16, 20, 18, 22), 5, 5)
        p.drawRoundedRect(QRectF(30, 24, 18, 22), 5, 5)
        if color_dot is not None:
            p.setPen(Qt.NoPen)
            p.setBrush(color_dot)
            p.drawEllipse(QPointF(52, 12), 9, 9)
        p.end()
        return QIcon(pm)

    tray = QSystemTrayIcon(make_icon())
    menu = QMenu()
    tray.setContextMenu(menu)
    tray.setToolTip("AirCopy")
    state = {"name": opts.get("name", "This computer"), "devices": [], "edges_enabled": True}

    def rebuild_menu() -> None:
        menu.clear()
        online = [d for d in state["devices"] if d.get("online")]
        head = menu.addAction(f"AirCopy · {'Connected to ' + online[0]['name'] if online else 'Waiting for your other computer'}")
        head.setEnabled(False)
        menu.addSeparator()
        for d in state["devices"]:
            arrow = {"left": " ←", "right": " →", "top": " ↑", "bottom": " ↓"}.get(d.get("edge") or "", "")
            a = menu.addAction(f"{'●' if d.get('online') else '○'}  {d['name']}{arrow}")
            a.setEnabled(False)
        placed = [d for d in state["devices"] if d.get("edge")]
        if placed:
            menu.addSeparator()
            for d in placed:
                act = menu.addAction(f"Send clipboard to {d['name']}")
                act.setEnabled(bool(d.get("online")))
                act.triggered.connect(lambda _=False, e=d["edge"]: evt_q.put(("tray", "send_edge", e)))
        menu.addSeparator()
        menu.addAction("Open AirCopy settings…").triggered.connect(lambda: evt_q.put(("tray", "open_dashboard", None)))
        tog = menu.addAction("Send by dragging to screen edges")
        tog.setCheckable(True)
        tog.setChecked(bool(state["edges_enabled"]))
        tog.triggered.connect(lambda checked: evt_q.put(("tray", "edges_enabled", bool(checked))))
        menu.addSeparator()
        menu.addAction("Quit AirCopy").triggered.connect(lambda: evt_q.put(("tray", "quit", None)))
        tray.setIcon(make_icon(QColor(52, 211, 153) if online else None))
        tray.setToolTip(f"AirCopy · {len(online)} of {len(state['devices'])} devices online")

    rebuild_menu()
    if QSystemTrayIcon.isSystemTrayAvailable():
        tray.show()
    tray.activated.connect(lambda reason: evt_q.put(("tray", "open_dashboard", None)) if reason == QSystemTrayIcon.DoubleClick else None)

    # ---- command pump --------------------------------------------------------
    def pump() -> None:
        try:
            while True:
                cmd, args = cmd_q.get_nowait()
                if cmd == "quit":
                    tray.hide()
                    app.quit()
                    return
                if cmd == "tray":
                    state.update(args)
                    rebuild_menu()
                elif cmd == "drop_show":
                    drop.show_at(args.get("edge", ""), args.get("device", ""))
                elif cmd == "drop_hide":
                    drop.hide_soon()
                elif cmd == "effects":
                    nonlocal_effects["on"] = bool(args.get("on", True))
                elif nonlocal_effects["on"]:
                    for o in overlays:
                        o.handle(cmd, args)
        except queue.Empty:
            pass

    nonlocal_effects = {"on": effects_on}
    pump_timer = QTimer()
    pump_timer.setInterval(10)
    pump_timer.timeout.connect(pump)
    pump_timer.start()
    app.screenAdded.connect(lambda *_: overlays.__setitem__(slice(None), build_overlays()))
    app.screenRemoved.connect(lambda *_: overlays.__setitem__(slice(None), build_overlays()))
    evt_q.put(("ready", {"reduced_motion": reduced, "screens": len(overlays), "tray": QSystemTrayIcon.isSystemTrayAvailable()}))
    app.exec()
