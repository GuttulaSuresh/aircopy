"""Persistent, user-editable configuration for an AirCopy agent.

Everything lives under a single data directory (default ``~/.aircopy``):

    config.json     user settings (this module)
    identity.key    the device's long-term X25519 private key (0600)
    trusted.json    paired devices and their public keys
    models/         MediaPipe model files
"""
from __future__ import annotations

import json
import os
import platform
import socket
import threading
import uuid
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

DEFAULT_PEER_PORT = 47800  # LAN-facing: pairing + encrypted transfers
DEFAULT_LOCAL_PORT = 47801  # localhost-only: dashboard + control API


def default_data_dir() -> Path:
    return Path(os.environ.get("AIRCOPY_HOME", Path.home() / ".aircopy"))


@dataclass
class GestureSettings:
    # gesture name -> action ("copy" | "paste" | "cancel" | "none")
    bindings: dict[str, str] = field(
        default_factory=lambda: {
            "pinch": "copy",
            "fist": "copy",
            "open_palm": "paste",
            "swipe_left": "cancel",
            "swipe_right": "none",
        }
    )
    min_confidence: float = 0.6  # classifier confidence needed for a frame to count
    detection_confidence: float = 0.6  # MediaPipe hand presence threshold
    stable_frames: int = 4  # consecutive agreeing frames before a gesture is "held"
    cooldown_s: float = 1.2  # min time between two actions of the same kind
    pinch_threshold: float = 0.33  # thumb-index distance / palm size
    release_requires_closed_first: bool = True  # open palm only pastes after pinch/fist
    closed_memory_s: float = 2.5  # how long a seen pinch/fist "arms" a release
    swipe_min_speed: float = 1.6  # palm widths per second
    camera_index: int = 0
    camera_width: int = 640
    camera_height: int = 480
    mirror_preview: bool = True


@dataclass
class TransferSettings:
    auto_copy_selection: bool = True  # send Ctrl/Cmd+C on grab so the current selection is captured
    auto_paste: bool = True  # send Ctrl/Cmd+V after writing the clipboard on the target
    offer_ttl_s: float = 45.0  # how long a grabbed item waits to be dropped
    inline_limit_bytes: int = 512 * 1024  # smaller payloads ride along with the offer
    max_transfer_mb: int = 512
    receive_dir: str = str(Path.home() / "Downloads" / "AirCopy")
    chunk_bytes: int = 1024 * 1024


@dataclass
class PrivacySettings:
    keep_history: bool = True
    history_ttl_s: int = 600  # history entries (metadata + preview) expire after 10 min
    history_store_previews: bool = True
    confirm_sensitive: bool = True  # passwords, keys, card numbers need an explicit OK
    camera_enabled: bool = False  # gestures are optional; turn the camera on from the dashboard
    show_overlay: bool = True


EDGES = ("left", "right", "top", "bottom")


@dataclass
class EdgeSettings:
    enabled: bool = True  # drag content to a screen edge to send it to the device on that side
    # edge -> paired device id ("" = nothing on that side)
    layout: dict[str, str] = field(default_factory=lambda: {e: "" for e in EDGES})
    margin_px: int = 3  # how close to the edge the cursor must be
    drag_threshold_px: int = 12  # movement with the button held before it counts as a drag
    hotkeys: bool = True  # Ctrl+Alt+arrow (Cmd+Option+arrow on a Mac) sends the clipboard that way
    clipboard_sync: bool = False  # share every copy with paired devices automatically
    sync_max_kb: int = 512


@dataclass
class Config:
    device_id: str = field(default_factory=lambda: uuid.uuid4().hex[:16])
    device_name: str = field(default_factory=lambda: f"{socket.gethostname()} ({platform.system()})")
    peer_port: int = DEFAULT_PEER_PORT
    local_port: int = DEFAULT_LOCAL_PORT
    advertise: bool = True  # mDNS advertisement on the LAN
    theme: str = "system"  # "light" | "dark" | "system"
    gestures: GestureSettings = field(default_factory=GestureSettings)
    transfer: TransferSettings = field(default_factory=TransferSettings)
    privacy: PrivacySettings = field(default_factory=PrivacySettings)
    edge: EdgeSettings = field(default_factory=EdgeSettings)

    # not persisted
    data_dir: Path = field(default_factory=default_data_dir, repr=False, compare=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    # ---- persistence -------------------------------------------------
    @property
    def path(self) -> Path:
        return self.data_dir / "config.json"

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for f in fields(self):
            if f.name in ("data_dir", "_lock"):
                continue
            v = getattr(self, f.name)
            out[f.name] = asdict(v) if hasattr(v, "__dataclass_fields__") else v
        return out

    def save(self) -> None:
        with self._lock:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.to_dict(), indent=2))
            tmp.replace(self.path)

    @classmethod
    def load(cls, data_dir: Path | None = None) -> "Config":
        data_dir = Path(data_dir) if data_dir else default_data_dir()
        cfg = cls(data_dir=data_dir)
        if cfg.path.exists():
            try:
                cfg.update(json.loads(cfg.path.read_text()))
            except (json.JSONDecodeError, TypeError, ValueError):
                pass  # corrupt config: fall back to defaults but keep the file for inspection
        else:
            cfg.save()
        return cfg

    def update(self, patch: dict[str, Any]) -> None:
        """Apply a (possibly partial, nested) dict of settings with type checking."""
        _merge(self, patch)


_SECTIONS = {"gestures": GestureSettings, "transfer": TransferSettings, "privacy": PrivacySettings, "edge": EdgeSettings}
_ACTIONS = {"copy", "paste", "cancel", "none"}
_GESTURES = {"pinch", "fist", "open_palm", "swipe_left", "swipe_right"}


def _merge(obj: Any, patch: dict[str, Any]) -> None:
    for key, value in patch.items():
        if key.startswith("_") or key == "data_dir" or not hasattr(obj, key):
            continue
        current = getattr(obj, key)
        if key in _SECTIONS and isinstance(value, dict):
            _merge(current, value)
        elif key == "layout" and isinstance(value, dict):
            for edge, dev in value.items():
                if edge in EDGES:
                    current[edge] = str(dev or "")[:64]
        elif key == "bindings" and isinstance(value, dict):
            for g, a in value.items():
                if g in _GESTURES and a in _ACTIONS:
                    current[g] = a
        elif isinstance(current, bool):
            setattr(obj, key, bool(value))
        elif isinstance(current, int) and not isinstance(current, bool):
            setattr(obj, key, int(value))
        elif isinstance(current, float):
            setattr(obj, key, float(value))
        elif isinstance(current, str):
            setattr(obj, key, str(value))
