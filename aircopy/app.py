"""The AirCopy agent: wires every service together and runs both servers."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import signal
import platform
import time
from pathlib import Path

import uvicorn

from .api.local_api import create_local_app
from .api.peer_api import create_peer_app, serve_peer_socket
from .clipboard.base import create_backend
from .clipboard.keys import KeySender, NullKeySender
from .config import Config
from .core.coordinator import Coordinator
from .core.events import EventBus
from .core.history import History
from .discovery.mdns import Discovery, primary_ip
from .security.identity import Identity
from .security.pairing import PairingHost, build_pair_uri
from .security.trust import TrustStore
from .transfer.peer_client import pair_with
from .transfer.relay import RelayListener

log = logging.getLogger("aircopy")


class Agent:
    def __init__(
        self,
        cfg: Config,
        *,
        clipboard: str = "auto",
        camera: bool = True,
        keys: bool = True,
        discovery: bool = True,
        overlay: bool = True,
        dev: bool = False,
        relay_url: str = "",
        bind_host: str = "0.0.0.0",
        edge: bool = True,
        shell: bool = True,
    ):
        self.cfg = cfg
        self.dev = dev
        self.bind_host = bind_host
        self.relay_url = relay_url
        self.bus = EventBus()
        self.identity = Identity.load_or_create(cfg.data_dir, cfg.device_id)
        self.trust = TrustStore(cfg.data_dir / "trusted.json")
        self.pairing = PairingHost(self.identity, self.trust)
        self.clipboard = create_backend(clipboard)
        if clipboard == "memory":
            # Demo mode: the clipboard is simulated, so pressing Ctrl/Cmd+C or V would hit
            # whatever real window has focus (in a terminal Ctrl+C stops the command).
            self.keys = NullKeySender("Off in demo mode (simulated clipboard).")
        else:
            self.keys = KeySender() if keys else NullKeySender()
        self.history = History(cfg.privacy)
        self.overlay = None
        self.shell = None  # Qt tray + edge glow (aircopy.shell); replaces the Tk overlay when available
        self.shell_bridge = None
        if shell and overlay and cfg.privacy.show_overlay and clipboard != "memory":
            from .shell.client import ShellClient, qt_available

            if qt_available():
                self.shell = ShellClient({"name": cfg.device_name})
        if self.shell is None and overlay and cfg.privacy.show_overlay:
            from .overlay import Overlay

            ov = Overlay()
            self.overlay = ov if ov.start() else None
        self.coordinator = Coordinator(cfg, self.identity, self.trust, self.clipboard, self.keys, self.bus, self.history, self.overlay, relay_url)
        self.ip = primary_ip() if bind_host in ("0.0.0.0", "") else bind_host
        self.discovery = (
            Discovery(cfg.device_id, cfg.device_name, cfg.peer_port, self.identity.fingerprint, platform.system(), on_change=lambda: self.bus.emit("devices_changed"))
            if discovery
            else None
        )
        self.camera_wanted = camera
        self.edge_wanted = edge
        self.edge = None  # EdgeService
        self.clipsync = None  # ClipboardSync
        self.engine = None
        self.relay: RelayListener | None = None
        self._servers: list[uvicorn.Server] = []

    # ---- camera -----------------------------------------------------------
    def _make_engine(self):
        from .gestures.engine import GestureEngine
        from .gestures.model import find_model

        return GestureEngine(
            self.cfg.gestures,
            find_model(self.cfg.data_dir),
            on_event=self.coordinator.on_gesture,
            on_status=lambda s: self.bus.emit("camera", **s),
        )

    def set_camera(self, enabled: bool) -> None:
        self.cfg.privacy.camera_enabled = enabled
        self.cfg.save()
        if enabled and self.camera_wanted:
            if not self.engine:
                self.engine = self._make_engine()
            self.engine.start()
        elif self.engine:
            self.engine.stop()
        self.bus.emit("camera", **(self.engine.status if self.engine else {"running": False}))

    # ---- settings ---------------------------------------------------------
    def apply_settings(self, patch: dict) -> None:
        self.cfg.update(patch)
        self.cfg.save()
        if self.engine:
            self.engine.sm.mirror = self.cfg.gestures.mirror_preview
        self.bus.emit("settings_changed", settings=self.cfg.to_dict())

    # ---- pairing ----------------------------------------------------------
    def pair_uri(self, code: str) -> str:
        return build_pair_uri(self.identity.device_id, self.cfg.device_name, self.ip, self.cfg.peer_port, self.identity.public_bytes, code)

    async def join(self, host: str, port: int, code: str, expected_public_key: bytes | None = None) -> dict:
        res = await pair_with(
            host, port, code, self.identity, self.trust, self.cfg.device_name, self.cfg.peer_port, platform.system(), expected_public_key
        )
        self.bus.emit("paired", device=res)
        self.bus.emit("devices_changed")
        asyncio.create_task(self.coordinator.ping_all())
        return res

    def on_paired(self, device_id: str | None) -> None:
        dev = self.trust.get(device_id or "")
        if dev:
            from .security.crypto import safety_number

            self.bus.emit(
                "paired",
                device={"device_id": dev.device_id, "name": dev.name, "fingerprint": dev.fingerprint, "safety_number": safety_number(self.identity.public_bytes, dev.public_bytes)},
            )
        self.bus.emit("devices_changed")
        asyncio.create_task(self.coordinator.ping_all())

    async def serve_socket(self, sock) -> None:
        await serve_peer_socket(self, sock)

    # ---- views ------------------------------------------------------------
    def devices(self) -> dict:
        from .security.crypto import safety_number

        trusted = []
        ids = set()
        for d in self.trust.all():
            ids.add(d.device_id)
            trusted.append(
                {
                    "device_id": d.device_id,
                    "name": d.name,
                    "platform": d.platform,
                    "host": d.host,
                    "port": d.port,
                    "fingerprint": d.fingerprint,
                    "safety_number": safety_number(self.identity.public_bytes, d.public_bytes),
                    "online": self.coordinator.is_online(d.device_id),
                    "paired_at": d.paired_at,
                }
            )
        nearby = [d for d in (self.discovery.list() if self.discovery else []) if d["device_id"] not in ids]
        return {"trusted": trusted, "nearby": nearby}

    def snapshot(self) -> dict:
        w = self.pairing.window
        return {
            "device": {
                "device_id": self.identity.device_id,
                "name": self.cfg.device_name,
                "fingerprint": self.identity.fingerprint,
                "ip": self.ip,
                "peer_port": self.cfg.peer_port,
                "platform": platform.system(),
            },
            "capabilities": {
                "clipboard_backend": {"memory": "a simulated clipboard (demo mode)", "win32": "the Windows clipboard", "appkit": "the macOS pasteboard", "pyperclip": "pyperclip (text only)"}.get(self.clipboard.name, self.clipboard.name),
                "clipboard_formats": sorted(self.clipboard.capabilities),
                "keystrokes": self.keys.available,
                "keystrokes_note": getattr(self.keys, "reason", ""),
                "camera_available": self.camera_wanted,
                "discovery_error": self.discovery.error if self.discovery else "turned off with --no-discovery",
                "relay": {"url": self.relay_url, "connected": bool(self.relay and self.relay.connected)} if self.relay_url else None,
                "overlay": self.overlay is not None or self.shell is not None,
                "tray": self.shell is not None,
                "edge": self.edge.status if self.edge else {"running": False, "notes": ["Screen edges are off (--no-edge)."]},
            },
            "camera": self.engine.status if self.engine else {"running": False, "error": None if self.camera_wanted else "camera disabled (--no-camera)"},
            "devices": self.devices(),
            "transfer": self.coordinator.status(),
            "pairing": None if not w else {"code": w.code, "uri": self.pair_uri(w.code), "expires_at": w.expires_at},
            "settings": self.cfg.to_dict(),
            "history": self.history.list(),
            "dev": self.dev,
            "time": time.time(),
        }

    # ---- run --------------------------------------------------------------
    async def run(self, open_browser: bool = False, handle_signals: bool = False) -> None:
        loop = asyncio.get_running_loop()
        self.bus.bind(loop)
        await self.coordinator.start()
        if self.discovery:
            await asyncio.to_thread(self.discovery.start, self.cfg.advertise)
        if self.relay_url:
            self.relay = RelayListener(self.relay_url, self.identity.public_bytes, self.serve_socket)
            self.relay.start()
        if self.camera_wanted and self.cfg.privacy.camera_enabled:
            self.set_camera(True)
        if self.shell:
            from .shell.bridge import ShellBridge

            try:
                self.shell.start()
                self.shell_bridge = ShellBridge(self, self.shell)
                self.shell_bridge.start(loop)
                self.shell_bridge.attach_reader()
            except Exception as exc:
                log.warning("tray/animations unavailable: %s", exc)
                self.shell = self.shell_bridge = None
        from .edge.clipsync import ClipboardSync

        self.clipsync = ClipboardSync(self)
        self.clipsync.start()
        if self.edge_wanted:
            from .edge.service import EdgeService

            self.edge = EdgeService(self)
            await asyncio.to_thread(self.edge.start, loop)

        peer = uvicorn.Server(uvicorn.Config(create_peer_app(self), host=self.bind_host, port=self.cfg.peer_port, log_level="warning", ws_max_size=9 * 1024 * 1024, timeout_graceful_shutdown=2))
        local = uvicorn.Server(uvicorn.Config(create_local_app(self), host="127.0.0.1", port=self.cfg.local_port, log_level="warning", timeout_graceful_shutdown=2))
        for s in (peer, local):
            # Two servers share one process: uvicorn would let each grab SIGINT/SIGTERM and only
            # the last one would stop. We own signal handling and stop both together.
            s.install_signal_handlers = lambda: None
            s.capture_signals = contextlib.nullcontext
        self._servers = [peer, local]
        if handle_signals:
            self._install_signal_handlers(loop)
        url = f"http://127.0.0.1:{self.cfg.local_port}/"
        log.info("AirCopy '%s' ready: dashboard %s  |  peers on %s:%s", self.cfg.device_name, url, self.ip, self.cfg.peer_port)
        print(f"\n  AirCopy is running as “{self.cfg.device_name}”\n  Dashboard:  {url}\n  LAN address: {self.ip}:{self.cfg.peer_port}   key {self.identity.fingerprint}\n")
        if open_browser:
            loop.call_later(1.0, _open_browser, url)
        try:
            await asyncio.gather(peer.serve(), local.serve())
        finally:
            await self.shutdown()

    def _install_signal_handlers(self, loop: asyncio.AbstractEventLoop) -> None:
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, self.request_stop)
            except (NotImplementedError, RuntimeError, ValueError):  # Windows / non-main thread
                try:
                    signal.signal(sig, lambda *_: loop.call_soon_threadsafe(self.request_stop))
                except ValueError:
                    pass

    def request_stop(self) -> None:
        for s in self._servers:
            s.should_exit = True

    async def shutdown(self) -> None:
        await self.coordinator.stop()
        if self.clipsync:
            await self.clipsync.stop()
        if self.edge:
            await asyncio.to_thread(self.edge.stop)
        if self.relay:
            await self.relay.stop()
        if self.engine:
            await asyncio.to_thread(self.engine.stop)
        if self.discovery:
            await asyncio.to_thread(self.discovery.stop)
        if self.shell_bridge:
            await self.shell_bridge.stop()
        if self.shell:
            await asyncio.to_thread(self.shell.stop)
        if self.overlay:
            self.overlay.stop()


def _open_browser(url: str) -> None:
    import webbrowser

    webbrowser.open(url)
