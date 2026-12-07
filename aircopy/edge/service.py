"""Runs edge transfers: mouse hook -> detector -> drop panel -> coordinator.

Threads: pynput's mouse listener and hotkey listener each run their own
thread; a reader thread waits for drops from the panel process. Everything
that touches transfer state is handed to the agent's asyncio loop.
"""
from __future__ import annotations

import asyncio
import logging
import sys
import threading
import time

from ..clipboard.item import ClipItem
from .detector import DragEdgeDetector, panel_geometry
from .geometry import Bounds, make_dpi_aware, virtual_screen
from . import permissions

log = logging.getLogger("aircopy.edge")

HOTKEYS_WIN = {"left": "<ctrl>+<alt>+<left>", "right": "<ctrl>+<alt>+<right>", "top": "<ctrl>+<alt>+<up>", "bottom": "<ctrl>+<alt>+<down>"}
HOTKEYS_MAC = {"left": "<cmd>+<alt>+<left>", "right": "<cmd>+<alt>+<right>", "top": "<cmd>+<alt>+<up>", "bottom": "<cmd>+<alt>+<down>"}


class EdgeService:
    def __init__(self, agent, *, use_hooks: bool = True, use_strip: bool = True):
        self.agent = agent
        self.cfg = agent.cfg
        self.use_hooks = use_hooks
        self.use_strip = use_strip
        self.loop: asyncio.AbstractEventLoop | None = None
        self.bounds: Bounds | None = None
        self.detector: DragEdgeDetector | None = None
        self.strip = None
        self._mouse = None
        self._keys = None
        self._reader: threading.Thread | None = None
        self._owns_strip = True
        self.status: dict = {"running": False, "drop_panel": "off", "hooks": "off", "notes": []}

    # ---- which edges have a device -------------------------------------
    def device_for(self, edge: str):
        dev_id = self.cfg.edge.layout.get(edge) or ""
        return self.agent.trust.get(dev_id) if dev_id else None

    def active_edges(self) -> set[str]:
        return {e for e in self.cfg.edge.layout if self.device_for(e)}

    # ---- lifecycle ------------------------------------------------------
    def start(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop
        perm = permissions.check()
        self.status["notes"] = list(perm["notes"])
        shell = getattr(self.agent, "shell", None)
        if self.use_strip and shell is not None:
            self.strip = shell  # Qt drop card; the shell bridge reads its events
            self._owns_strip = False
            self.status["drop_panel"] = "on"
        elif self.use_strip:
            try:
                from .strip import DropStrip

                self.strip = DropStrip()
                self.strip.start()
                self._reader = threading.Thread(target=self._read_panel, name="aircopy-edge-reader", daemon=True)
                self._reader.start()
                self.status["drop_panel"] = "starting"
            except Exception as exc:
                self.status["drop_panel"] = f"unavailable: {exc}"
        if self.use_hooks and perm["ok"]:
            self._start_hooks()
        elif self.use_hooks:
            self.status["hooks"] = "needs permission"
        self.status["running"] = True
        self._emit()

    def _start_hooks(self) -> None:
        try:
            make_dpi_aware()
            self.bounds = virtual_screen()
            self.detector = DragEdgeDetector(
                self.bounds, self.active_edges, margin=self.cfg.edge.margin_px, drag_threshold=self.cfg.edge.drag_threshold_px
            )
            from pynput import mouse

            self._mouse = mouse.Listener(on_move=self._on_move, on_click=self._on_click)
            self._mouse.daemon = True
            self._mouse.start()
            self.status["hooks"] = "on"
            self.status["screen"] = [self.bounds.x0, self.bounds.y0, self.bounds.width, self.bounds.height]
        except Exception as exc:
            self.status["hooks"] = f"unavailable: {str(exc).splitlines()[0] if str(exc) else exc.__class__.__name__}"
            log.warning("edge detection unavailable: %s", exc)
        if self.cfg.edge.hotkeys:
            self._start_hotkeys()

    def _start_hotkeys(self) -> None:
        try:
            from pynput import keyboard

            combos = HOTKEYS_MAC if sys.platform == "darwin" else HOTKEYS_WIN
            self._keys = keyboard.GlobalHotKeys({combo: (lambda e=edge: self.hotkey(e)) for edge, combo in combos.items()})
            self._keys.daemon = True
            self._keys.start()
            self.status["shortcuts"] = "on"
        except Exception as exc:
            self.status["shortcuts"] = f"unavailable: {exc.__class__.__name__}"

    def stop(self) -> None:
        for l in (self._mouse, self._keys):
            try:
                if l:
                    l.stop()
            except Exception:
                pass
        if self.strip and self._owns_strip:
            self.strip.stop()
        self.status["running"] = False

    def _emit(self) -> None:
        self.agent.bus.emit("edge_status", **self.status)

    # ---- mouse hook callbacks (pynput thread) ---------------------------
    def _on_click(self, x, y, button, pressed):
        if self.detector is None or getattr(button, "name", "") != "left":
            return
        events = self.detector.press(x, y) if pressed else self.detector.release(x, y)
        self._handle(events)
        fx = getattr(self.agent, "shell_bridge", None)
        if fx and not pressed:
            fx.drag_end()

    def _on_move(self, x, y):
        if self.detector is not None and self.detector.pressed:
            self._handle(self.detector.move(x, y))
            fx = getattr(self.agent, "shell_bridge", None)
            if fx and self.bounds and self.cfg.edge.enabled and getattr(self.detector, "dragging", True):
                fx.drag_move(x, y, self.bounds, self.active_edges())

    def _handle(self, events) -> None:
        if not self.cfg.edge.enabled:
            return
        for ev in events:
            if ev.kind == "show" and self.strip and self.bounds:
                dev = self.device_for(ev.edge)
                if dev:
                    self.strip.show(ev.edge, panel_geometry(ev.edge, ev.x, ev.y, self.bounds), dev.name)
            elif ev.kind in ("hide", "released") and self.strip:
                self.strip.hide()

    # ---- results from the panel process --------------------------------
    def _read_panel(self) -> None:
        while self.strip and (self.strip.alive or not self.strip.evt_q.empty()):
            try:
                msg = self.strip.evt_q.get(timeout=0.5)
            except Exception:
                continue
            if msg[0] == "ready":
                self.status["drop_panel"] = "on"
                self._emit()
            elif msg[0] == "error":
                self.status["drop_panel"] = msg[1]
                self._emit()
            elif msg[0] == "drop":
                _, edge, kind, data = msg
                self.dropped(edge, kind, data)
        if self.status.get("drop_panel") in ("on", "starting"):
            self.status["drop_panel"] = "stopped"

    # ---- actions (any thread) -----------------------------------------
    def dropped(self, edge: str, kind: str, data) -> None:
        """Content was dropped on the panel at ``edge``."""
        dev = self.device_for(edge)
        if not dev:
            self.agent.bus.emit("error", message=f"No paired device is set for the {edge} edge.")
            return
        try:
            item = ClipItem.from_paths(list(data), max_bytes=self.cfg.transfer.max_transfer_mb * 1024 * 1024) if kind == "files" else ClipItem.from_text(str(data))
        except ValueError as exc:
            self.agent.bus.emit("error", message=str(exc))
            return
        self._send(dev, item, "edge")

    def hotkey(self, edge: str) -> None:
        dev = self.device_for(edge)
        if not dev:
            self.agent.bus.emit("error", message=f"No paired device is set for the {edge} edge. Arrange your devices under Screen edges.")
            return
        item = self.agent.clipboard.read()
        if not item:
            self.agent.bus.emit("nothing_to_copy", message="Your clipboard is empty. Copy something first, then press the shortcut.")
            return
        self._send(dev, item, "hotkey")

    def _send(self, dev, item: ClipItem, trigger: str) -> None:
        if not self.loop:
            return
        asyncio.run_coroutine_threadsafe(
            self.agent.coordinator.grab(trigger=trigger, item=item, only_device=dev.device_id, auto_drop=True), self.loop
        )
