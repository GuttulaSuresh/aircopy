"""Turns real AirCopy events into shell animations. No event, no animation.

``map_event`` is pure (tested without Qt). ``ShellBridge`` subscribes to the
bus, tracks online transitions, syncs the connect glow with the peer, keeps the
tray menu current and answers tray clicks.
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time
from typing import Callable

log = logging.getLogger("aircopy.shell")

BIG_BYTES = 2 * 1024 * 1024  # above this a transfer shows a progress bar
CONNECT_DEDUPE_S = 10.0
PROXIMITY_ZONE_PX = 320.0


def _summary(ev: dict) -> str:
    s = (ev.get("meta") or {}).get("summary") or ""
    return s if len(s) <= 48 else s[:47] + "…"


def map_event(ev: dict, edge_for_name: Callable[[str], str | None]) -> list[tuple[str, dict]]:
    """One bus event -> zero or more shell commands."""
    t = ev.get("type")
    meta = ev.get("meta") or {}
    oid = ev.get("offer_id", "")
    if t == "sending":
        to = ev.get("to") or []
        if not to:
            failed = ev.get("failed") or []
            name = failed[0]["name"] if failed else "Your other computer"
            return [("warn", {"edge": edge_for_name(name), "title": f"{name} isn't reachable", "message": "Check it's awake and on the same Wi-Fi"})]
        total = int(ev.get("total") or meta.get("size") or 0)
        return [("send", {"edge": edge_for_name(to[0]), "offer_id": oid, "to": to[0], "summary": _summary(ev), "total": total, "big": total > BIG_BYTES})]
    if t == "receiving":
        total = int(ev.get("total") or meta.get("size") or 0)
        src = ev.get("source", "")
        return [("receive", {"edge": edge_for_name(src), "offer_id": oid, "source": src, "summary": _summary(ev), "total": total, "big": total > BIG_BYTES})]
    if t == "progress":
        return [("progress", {"offer_id": oid, "done": int(ev.get("done", 0)), "total": int(ev.get("total", 0))})]
    if t == "delivered":
        return [("sent", {"offer_id": oid, "to": ev.get("to", ""), "summary": _summary(ev)})]
    if t == "dropped":
        src = ev.get("source", "")
        out = [("arrived", {"offer_id": oid, "source": src, "summary": _summary(ev), "pasted": bool(ev.get("auto_pasted")), "edge": edge_for_name(src)})]
        if not ev.get("push"):
            out.insert(0, ("clear", {}))
        return out
    if t == "grabbed":
        if not ev.get("reached"):
            return [("warn", {"title": "No device to send to", "message": "Your other computer isn't connected"})]
        return [("copied", {"detail": _summary(ev)})]
    if t == "offer_received":
        src = ev.get("source", "")
        return [("incoming", {"edge": edge_for_name(src), "source": src, "summary": _summary(ev) or "Content"})]
    if t in ("offer_withdrawn", "offer_expired", "expired", "cancelled", "returned"):
        return [("clear", {})]
    if t in ("error", "transfer_failed"):
        return [("warn", {"title": "Transfer failed" if t == "transfer_failed" else "AirCopy", "message": ev.get("message", "")[:90]})]
    if t == "nothing_to_copy":
        return [("warn", {"title": "Nothing to send", "message": "Copy something first"})]
    if t == "confirm_required":
        return [("warn", {"title": "Looks sensitive", "message": "Confirm in AirCopy before it's sent"})]
    if t == "gesture" and ev.get("gesture") in ("closed_fist", "pinch", "open_palm"):
        label = {"closed_fist": "Grab", "pinch": "Pinch", "open_palm": "Open hand"}[ev["gesture"]]
        return [("gesture", {"label": label})]
    return []


def proximity(x: float, y: float, bounds, edges) -> tuple[str, float, float] | None:
    """Nearest active desktop edge within the glow zone -> (edge, level 0..1, along px)."""
    best = None
    for e in edges:
        d = {"left": x - bounds.x0, "right": bounds.x1 - x, "top": y - bounds.y0, "bottom": bounds.y1 - y}.get(e)
        if d is None or d > PROXIMITY_ZONE_PX:
            continue
        if best is None or d < best[1]:
            best = (e, d)
    if best is None:
        return None
    e, d = best
    level = max(0.0, min(1.0, 1.0 - d / PROXIMITY_ZONE_PX)) ** 1.6
    along = (y - bounds.y0) if e in ("left", "right") else (x - bounds.x0)
    return e, level, along


class ShellBridge:
    def __init__(self, agent, client) -> None:
        self.agent = agent
        self.client = client
        self._online: set[str] = set()
        self._last_connect: dict[str, float] = {}
        self._task: asyncio.Task | None = None
        self._reader: threading.Thread | None = None
        self._last_prox = 0.0
        self._prox_on = False

    # ---- layout lookups --------------------------------------------------
    def edge_for_id(self, device_id: str) -> str | None:
        for edge, dev in self.agent.cfg.edge.layout.items():
            if dev and dev == device_id:
                return edge
        return None

    def edge_for_name(self, name: str) -> str | None:
        for d in self.agent.trust.all():
            if d.name == name:
                return self.edge_for_id(d.device_id)
        return None

    # ---- lifecycle -------------------------------------------------------
    def start(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop
        self._online = {d.device_id for d in self.agent.trust.all() if self.agent.coordinator.is_online(d.device_id)}
        self._task = loop.create_task(self._pump())
        self.push_tray()

    def attach_reader(self) -> None:
        """Read tray clicks from the shell when EdgeService isn't reading its queue."""
        self._reader = threading.Thread(target=self._read_events, name="aircopy-shell-reader", daemon=True)
        self._reader.start()

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()

    async def _pump(self) -> None:
        q = self.agent.bus.subscribe()
        try:
            while True:
                ev = await q.get()
                try:
                    self.on_event(ev)
                except Exception:
                    log.exception("shell event %s", ev.get("type"))
        finally:
            self.agent.bus.unsubscribe(q)

    def on_event(self, ev: dict) -> None:
        t = ev.get("type")
        if t == "devices_changed":
            self._check_online()
            self.push_tray()
            return
        if t in ("settings_changed", "paired"):
            self.push_tray()
            return
        if t == "peer_fx" and ev.get("what") == "connect":
            self._play_connect(ev.get("device_id", ""), announce=False)
            return
        for cmd, args in map_event(ev, self.edge_for_name):
            self.client.fx(cmd, args)

    # ---- connection glow, in sync on both laptops --------------------------
    def _check_online(self) -> None:
        now_online = {d.device_id for d in self.agent.trust.all() if self.agent.coordinator.is_online(d.device_id)}
        for dev_id in now_online - self._online:
            self._play_connect(dev_id, announce=True)
        for dev_id in self._online - now_online:
            d = self.agent.trust.get(dev_id)
            self.client.fx("disconnect", {"device": dev_id, "name": d.name if d else "Device", "edge": self.edge_for_id(dev_id)})
        self._online = now_online

    def _play_connect(self, dev_id: str, announce: bool) -> None:
        now = time.monotonic()
        if now - self._last_connect.get(dev_id, -1e9) < CONNECT_DEDUPE_S:
            return
        self._last_connect[dev_id] = now
        self._online.add(dev_id)
        d = self.agent.trust.get(dev_id)
        if not d:
            return
        self.client.fx("connect", {"device": dev_id, "name": d.name, "edge": self.edge_for_id(dev_id)})
        if announce:  # tell the peer so its glow starts on the same beat
            asyncio.ensure_future(self.agent.coordinator.send_fx(dev_id, "connect"))

    # ---- drag-toward-edge glow (pynput thread) ----------------------------
    def drag_move(self, x: float, y: float, bounds, edges) -> None:
        now = time.monotonic()
        if now - self._last_prox < 1 / 30:
            return
        self._last_prox = now
        hit = proximity(x, y, bounds, edges)
        if hit:
            e, level, along = hit
            self.client.fx("proximity", {"edge": e, "level": level, "along": along})
            self._prox_on = True
        elif self._prox_on:
            self.client.fx("proximity_end", {})
            self._prox_on = False

    def drag_end(self) -> None:
        if self._prox_on:
            self.client.fx("proximity_end", {})
            self._prox_on = False

    # ---- tray ------------------------------------------------------------
    def push_tray(self) -> None:
        devs = []
        for d in self.agent.trust.all():
            devs.append({"name": d.name, "online": self.agent.coordinator.is_online(d.device_id), "edge": self.edge_for_id(d.device_id)})
        self.client.tray(name=self.agent.cfg.device_name, devices=devs, edges_enabled=bool(self.agent.cfg.edge.enabled))

    def tray_action(self, action: str, arg) -> None:
        a = self.agent
        if action == "send_edge" and a.edge:
            a.edge.hotkey(str(arg))
        elif action == "open_dashboard":
            from ..app import _open_browser

            _open_browser(f"http://127.0.0.1:{a.cfg.local_port}/")
        elif action == "edges_enabled":
            self.loop.call_soon_threadsafe(a.apply_settings, {"edge": {"enabled": bool(arg)}})
        elif action == "quit":
            self.loop.call_soon_threadsafe(a.request_stop)

    def _read_events(self) -> None:
        while self.client.alive or not self.client.evt_q.empty():
            try:
                msg = self.client.evt_q.get(timeout=0.5)
            except Exception:
                continue
            if msg[0] == "tray":
                self.tray_action(msg[1], msg[2])
            elif msg[0] == "drop" and self.agent.edge:
                self.agent.edge.dropped(msg[1], msg[2], msg[3])
