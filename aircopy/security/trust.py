"""Trust store: the set of paired devices we will talk to."""
from __future__ import annotations

import json
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .crypto import b64d, b64e, fingerprint


@dataclass
class TrustedDevice:
    device_id: str
    name: str
    public_key: str  # base64url raw X25519
    host: str = ""
    port: int = 0
    paired_at: float = field(default_factory=time.time)
    last_seen: float = 0.0
    platform: str = ""

    @property
    def public_bytes(self) -> bytes:
        return b64d(self.public_key)

    @property
    def fingerprint(self) -> str:
        return fingerprint(self.public_bytes)


class TrustStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.RLock()
        self._devices: dict[str, TrustedDevice] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text())
            for d in raw.get("devices", []):
                dev = TrustedDevice(**d)
                self._devices[dev.device_id] = dev
        except (json.JSONDecodeError, TypeError):
            pass

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"devices": [asdict(d) for d in self._devices.values()]}, indent=2))
        tmp.replace(self.path)

    def add(self, device_id: str, name: str, public_key: bytes, host: str = "", port: int = 0, platform: str = "") -> TrustedDevice:
        with self._lock:
            dev = TrustedDevice(device_id=device_id, name=name, public_key=b64e(public_key), host=host, port=port, platform=platform)
            self._devices[device_id] = dev
            self._save()
            return dev

    def remove(self, device_id: str) -> bool:
        with self._lock:
            existed = self._devices.pop(device_id, None) is not None
            if existed:
                self._save()
            return existed

    def get(self, device_id: str) -> TrustedDevice | None:
        with self._lock:
            return self._devices.get(device_id)

    def all(self) -> list[TrustedDevice]:
        with self._lock:
            return list(self._devices.values())

    def touch(self, device_id: str, host: str | None = None, port: int | None = None, name: str | None = None) -> None:
        with self._lock:
            dev = self._devices.get(device_id)
            if not dev:
                return
            changed = False
            if host and host != dev.host:
                dev.host, changed = host, True
            if port and port != dev.port:
                dev.port, changed = port, True
            if name and name != dev.name:
                dev.name, changed = name, True
            dev.last_seen = time.time()
            if changed:
                self._save()
