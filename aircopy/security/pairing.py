"""Device pairing.

Flow (host = device showing the code/QR, joiner = device entering/scanning it):

1. Host opens a pairing window: a random 8-character code (~40 bits), valid
   for 5 minutes and at most 5 wrong attempts.
2. Joiner fetches the host's public key (``GET /pair/info``). When pairing via
   QR the QR carries the full public key, and the joiner rejects a mismatch, so
   an active attacker on the LAN can't substitute their own key.
3. Joiner proves knowledge of the code, bound to both public keys:
   ``proof = HMAC(HKDF(ECDH(joiner, host), salt=code), "joiner"|ids|pubkeys)``.
4. Host verifies it (constant time), stores the joiner as trusted and answers
   with its own proof, which the joiner verifies before trusting the host.
5. Both screens show a 6-digit safety number derived from both keys. Users can
   compare it; this defeats an attacker who brute-forces a typed code offline.
"""
from __future__ import annotations

import hmac
import hashlib
import secrets
import threading
import time
from dataclasses import dataclass
from urllib.parse import parse_qs, quote, urlencode, urlparse

from .crypto import b64d, b64e, constant_time_eq, hkdf, link_key

CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"  # no 0/O/1/I/L
CODE_LEN = 8
PAIRING_TTL_S = 300
MAX_ATTEMPTS = 5


class PairingError(Exception):
    pass


def normalize_code(code: str) -> str:
    """Uppercase and drop separators, so "k7q2 9xmp" == "K7Q2-9XMP"."""
    return "".join(ch for ch in code.upper() if ch in CODE_ALPHABET)


def generate_code() -> str:
    raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LEN))
    return f"{raw[:4]}-{raw[4:]}"


def _pair_key(link: bytes, code: str) -> bytes:
    return hkdf(link, salt=normalize_code(code).encode(), info=b"pair")


def _transcript(role: str, joiner_id: str, host_id: str, joiner_pub: bytes, host_pub: bytes) -> bytes:
    return b"|".join([role.encode(), joiner_id.encode(), host_id.encode(), joiner_pub, host_pub])


def make_proof(role: str, link: bytes, code: str, joiner_id: str, host_id: str, joiner_pub: bytes, host_pub: bytes) -> str:
    mac = hmac.new(_pair_key(link, code), _transcript(role, joiner_id, host_id, joiner_pub, host_pub), hashlib.sha256)
    return b64e(mac.digest())


@dataclass
class PairingWindow:
    code: str
    expires_at: float
    attempts_left: int = MAX_ATTEMPTS

    @property
    def open(self) -> bool:
        return self.attempts_left > 0 and time.time() < self.expires_at


class PairingHost:
    """Server side of pairing; owns at most one open pairing window."""

    def __init__(self, identity, trust_store):
        self.identity = identity
        self.trust = trust_store
        self._window: PairingWindow | None = None
        self._lock = threading.Lock()

    def open_window(self, ttl_s: float = PAIRING_TTL_S) -> PairingWindow:
        with self._lock:
            self._window = PairingWindow(code=generate_code(), expires_at=time.time() + ttl_s)
            return self._window

    def close_window(self) -> None:
        with self._lock:
            self._window = None

    @property
    def window(self) -> PairingWindow | None:
        w = self._window
        return w if w and w.open else None

    def handle_request(self, req: dict, remote_host: str) -> dict:
        """Verify a joiner's proof. Returns host's response or raises PairingError."""
        with self._lock:
            w = self._window
            if not w or not w.open:
                raise PairingError("pairing is not open on this device")
            try:
                joiner_id = str(req["device_id"])
                joiner_pub = b64d(req["public_key"])
                proof = b64d(req["proof"])
            except (KeyError, ValueError) as exc:
                raise PairingError("malformed pairing request") from exc
            if len(joiner_pub) != 32 or joiner_id == self.identity.device_id:
                raise PairingError("malformed pairing request")
            link = link_key(self.identity.private_key, joiner_pub, self.identity.device_id, joiner_id)
            expected = b64d(
                make_proof("joiner", link, w.code, joiner_id, self.identity.device_id, joiner_pub, self.identity.public_bytes)
            )
            if not constant_time_eq(proof, expected):
                w.attempts_left -= 1
                if w.attempts_left <= 0:
                    self._window = None
                raise PairingError("wrong pairing code")
            code = w.code
            self._window = None  # one successful pairing per window

        self.trust.add(
            joiner_id,
            str(req.get("name", joiner_id))[:80],
            joiner_pub,
            host=remote_host,
            port=int(req.get("port", 0) or 0),
            platform=str(req.get("platform", ""))[:32],
        )
        return {
            "proof": make_proof("host", link, code, joiner_id, self.identity.device_id, joiner_pub, self.identity.public_bytes),
        }


# ---- QR / link payloads ------------------------------------------------------
def build_pair_uri(device_id: str, name: str, host: str, port: int, public_key: bytes, code: str) -> str:
    q = urlencode({"id": device_id, "n": name, "h": host, "p": port, "k": b64e(public_key), "c": code}, quote_via=quote)
    return f"aircopy://pair?{q}"


def parse_pair_uri(uri: str) -> dict:
    u = urlparse(uri.strip())
    if u.scheme != "aircopy" or u.netloc != "pair":
        raise PairingError("not an AirCopy pairing link")
    q = {k: v[0] for k, v in parse_qs(u.query).items()}
    try:
        return {
            "device_id": q["id"],
            "name": q.get("n", q["id"]),
            "host": q["h"],
            "port": int(q["p"]),
            "public_key": b64d(q["k"]),
            "code": q["c"],
        }
    except (KeyError, ValueError) as exc:
        raise PairingError("incomplete pairing link") from exc
