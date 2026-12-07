"""Long-term device identity (X25519 key pair) stored with owner-only permissions."""
from __future__ import annotations

import os
import stat
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from .crypto import fingerprint, link_key, public_key_bytes


class Identity:
    def __init__(self, device_id: str, private_key: X25519PrivateKey):
        self.device_id = device_id
        self.private_key = private_key
        self.public_bytes = public_key_bytes(private_key.public_key())

    @property
    def fingerprint(self) -> str:
        return fingerprint(self.public_bytes)

    def link_key_with(self, peer_id: str, peer_public: bytes) -> bytes:
        return link_key(self.private_key, peer_public, self.device_id, peer_id)

    @classmethod
    def load_or_create(cls, data_dir: Path, device_id: str) -> "Identity":
        path = Path(data_dir) / "identity.key"
        if path.exists():
            key = serialization.load_pem_private_key(path.read_bytes(), password=None)
            assert isinstance(key, X25519PrivateKey)
            return cls(device_id, key)
        key = X25519PrivateKey.generate()
        pem = key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        # create with 0600 from the start (on Windows the user profile ACL protects it)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, stat.S_IRUSR | stat.S_IWUSR)
        with os.fdopen(fd, "wb") as fh:
            fh.write(pem)
        return cls(device_id, key)
