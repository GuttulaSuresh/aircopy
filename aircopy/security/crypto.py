"""Cryptographic primitives for AirCopy.

Design (see docs/ARCHITECTURE.md §Security):

* Every device owns a long-term X25519 key pair (``Identity``).
* Pairing establishes mutual trust in each other's public keys (``pairing.py``).
* The static-static ECDH result, run through HKDF, gives a per-pair *link key*.
* Each connection mixes fresh 32-byte nonces from both sides into HKDF to derive two
  directional AES-256-GCM session keys. Fresh nonces mean old traffic can't be
  replayed into a new session; a strictly increasing per-direction counter
  (used as the GCM nonce) rejects replay/reordering inside a session.
* Only a party holding the link key can produce a valid first frame, so
  successful decryption authenticates the peer.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import struct

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

PROTOCOL_LABEL = b"aircopy/v1"


class CryptoError(Exception):
    pass


def b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def b64d(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def hkdf(secret: bytes, *, salt: bytes, info: bytes, length: int = 32) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=PROTOCOL_LABEL + b"|" + info).derive(secret)


def public_key_bytes(key: X25519PublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def fingerprint(pub: bytes) -> str:
    """Short human-comparable fingerprint of a public key, e.g. ``3F9A-1C22-77B0``."""
    h = hashlib.sha256(PROTOCOL_LABEL + pub).hexdigest().upper()[:12]
    return "-".join(h[i : i + 4] for i in range(0, 12, 4))


def link_key(private: X25519PrivateKey, peer_public: bytes, id_a: str, id_b: str) -> bytes:
    """Long-term symmetric key shared by two paired devices (order-independent)."""
    shared = private.exchange(X25519PublicKey.from_public_bytes(peer_public))
    lo, hi = sorted([id_a, id_b])
    return hkdf(shared, salt=b"link", info=f"{lo}|{hi}".encode())


def safety_number(pub_a: bytes, pub_b: bytes) -> str:
    """6-digit code both screens show after pairing so users can compare (SAS)."""
    lo, hi = sorted([pub_a, pub_b])
    n = int.from_bytes(hashlib.sha256(PROTOCOL_LABEL + b"sas" + lo + hi).digest()[:4], "big")
    return f"{n % 1_000_000:06d}"


def constant_time_eq(a: bytes, b: bytes) -> bool:
    return hmac.compare_digest(a, b)


class SessionCipher:
    """AES-256-GCM with a monotonically increasing counter nonce per direction."""

    def __init__(self, send_key: bytes, recv_key: bytes):
        self._send = AESGCM(send_key)
        self._recv = AESGCM(recv_key)
        self._send_ctr = 0
        self._recv_ctr = -1

    @classmethod
    def derive(cls, link: bytes, client_nonce: bytes, server_nonce: bytes, *, is_client: bool) -> "SessionCipher":
        if len(client_nonce) != 32 or len(server_nonce) != 32:
            raise CryptoError("session nonces must be 32 bytes")
        salt = client_nonce + server_nonce
        c2s = hkdf(link, salt=salt, info=b"c2s")
        s2c = hkdf(link, salt=salt, info=b"s2c")
        return cls(c2s, s2c) if is_client else cls(s2c, c2s)

    def encrypt(self, plaintext: bytes, aad: bytes = b"") -> bytes:
        ctr = self._send_ctr
        self._send_ctr += 1
        nonce = struct.pack(">IQ", 0, ctr)
        return nonce + self._send.encrypt(nonce, plaintext, PROTOCOL_LABEL + aad)

    def decrypt(self, frame: bytes, aad: bytes = b"") -> bytes:
        if len(frame) < 12 + 16:
            raise CryptoError("frame too short")
        nonce, body = frame[:12], frame[12:]
        _, ctr = struct.unpack(">IQ", nonce)
        if ctr <= self._recv_ctr:
            raise CryptoError("replayed or reordered frame")
        try:
            pt = self._recv.decrypt(nonce, body, PROTOCOL_LABEL + aad)
        except InvalidTag as exc:
            raise CryptoError("authentication failed") from exc
        self._recv_ctr = ctr
        return pt


def random_nonce() -> bytes:
    return os.urandom(32)
