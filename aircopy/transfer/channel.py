"""Authenticated, encrypted message channel over any WebSocket.

Wire format after the handshake: every WebSocket *binary* message is
``SessionCipher.encrypt( u32 header_len | header_json | body_bytes )``. The
JSON header carries the message type and metadata; the body carries raw
payload bytes (images, file chunks), so we never base64 large data.

Handshake (plaintext text frames, then encrypted frames)::

    C -> S  {"type":"hello","v":1,"device_id":C,"nonce":nC}
    S -> C  {"type":"hello","v":1,"device_id":S,"nonce":nS}   (or error + close)
    C -> S  E{"type":"auth", ...}       S proves nothing yet; C proves it has the link key
    S -> C  E{"type":"auth_ok", ...}    S proves it has the link key
"""
from __future__ import annotations

import abc
import asyncio
import json
import struct
from typing import Any

from ..security.crypto import CryptoError, SessionCipher, b64d, b64e, random_nonce

PROTOCOL_VERSION = 1
MAX_FRAME = 8 * 1024 * 1024
HANDSHAKE_TIMEOUT = 10.0


class ChannelError(Exception):
    pass


class RawSocket(abc.ABC):
    """Minimal WebSocket interface (adapters for Starlette and `websockets`)."""

    @abc.abstractmethod
    async def send_text(self, s: str) -> None: ...

    @abc.abstractmethod
    async def send_bytes(self, b: bytes) -> None: ...

    @abc.abstractmethod
    async def recv(self) -> str | bytes: ...

    @abc.abstractmethod
    async def close(self) -> None: ...

    remote_host: str = ""


class StarletteSocket(RawSocket):
    def __init__(self, ws):
        self.ws = ws
        self.remote_host = ws.client.host if ws.client else ""

    async def send_text(self, s: str) -> None:
        await self.ws.send_text(s)

    async def send_bytes(self, b: bytes) -> None:
        await self.ws.send_bytes(b)

    async def recv(self) -> str | bytes:
        msg = await self.ws.receive()
        if msg["type"] == "websocket.disconnect":
            raise ChannelError("peer disconnected")
        if msg.get("bytes") is not None:
            return msg["bytes"]
        return msg.get("text") or ""

    async def close(self) -> None:
        try:
            await self.ws.close()
        except Exception:
            pass


class WebsocketsSocket(RawSocket):
    def __init__(self, conn, remote_host: str = ""):
        self.conn = conn
        self.remote_host = remote_host

    async def send_text(self, s: str) -> None:
        await self.conn.send(s)

    async def send_bytes(self, b: bytes) -> None:
        await self.conn.send(b)

    async def recv(self) -> str | bytes:
        try:
            return await self.conn.recv()
        except Exception as exc:
            raise ChannelError(f"connection closed: {exc}") from exc

    async def close(self) -> None:
        try:
            await self.conn.close()
        except Exception:
            pass


def pack(header: dict[str, Any], body: bytes = b"") -> bytes:
    h = json.dumps(header, separators=(",", ":")).encode()
    return struct.pack(">I", len(h)) + h + body


def unpack(data: bytes) -> tuple[dict[str, Any], bytes]:
    if len(data) < 4:
        raise ChannelError("short frame")
    (n,) = struct.unpack(">I", data[:4])
    if n > len(data) - 4:
        raise ChannelError("bad header length")
    return json.loads(data[4 : 4 + n]), data[4 + n :]


class SecureChannel:
    def __init__(self, sock: RawSocket, cipher: SessionCipher, peer_id: str):
        self.sock = sock
        self.cipher = cipher
        self.peer_id = peer_id
        self._send_lock = asyncio.Lock()

    async def send(self, header: dict[str, Any], body: bytes = b"") -> None:
        frame = self.cipher.encrypt(pack(header, body))
        if len(frame) > MAX_FRAME:
            raise ChannelError("frame too large")
        async with self._send_lock:
            await self.sock.send_bytes(frame)

    async def recv(self, timeout: float | None = 30.0) -> tuple[dict[str, Any], bytes]:
        raw = await asyncio.wait_for(self.sock.recv(), timeout)
        if not isinstance(raw, (bytes, bytearray)):
            raise ChannelError("expected encrypted binary frame")
        try:
            return unpack(self.cipher.decrypt(bytes(raw)))
        except CryptoError as exc:
            raise ChannelError(f"decryption failed: {exc}") from exc

    async def close(self) -> None:
        await self.sock.close()

    # ---- handshakes ----------------------------------------------------
    @classmethod
    async def client_handshake(cls, sock: RawSocket, identity, trust, expected_peer: str, hello_extra: dict) -> tuple["SecureChannel", dict]:
        nonce_c = random_nonce()
        await sock.send_text(json.dumps({"type": "hello", "v": PROTOCOL_VERSION, "device_id": identity.device_id, "nonce": b64e(nonce_c)}))
        raw = await asyncio.wait_for(sock.recv(), HANDSHAKE_TIMEOUT)
        msg = json.loads(raw) if isinstance(raw, str) else {}
        if msg.get("type") != "hello":
            raise ChannelError(msg.get("error", "bad handshake"))
        if msg.get("device_id") != expected_peer:
            raise ChannelError("connected to an unexpected device")
        peer = trust.get(expected_peer)
        if not peer:
            raise ChannelError("device is not paired")
        link = identity.link_key_with(peer.device_id, peer.public_bytes)
        cipher = SessionCipher.derive(link, nonce_c, b64d(msg["nonce"]), is_client=True)
        ch = cls(sock, cipher, peer.device_id)
        await ch.send({"type": "auth", **hello_extra})
        reply, _ = await ch.recv(HANDSHAKE_TIMEOUT)
        if reply.get("type") != "auth_ok":
            raise ChannelError("authentication rejected")
        return ch, reply

    @classmethod
    async def server_handshake(cls, sock: RawSocket, identity, trust, hello_extra: dict) -> tuple["SecureChannel", dict]:
        raw = await asyncio.wait_for(sock.recv(), HANDSHAKE_TIMEOUT)
        msg = json.loads(raw) if isinstance(raw, str) else {}
        if msg.get("type") != "hello" or msg.get("v") != PROTOCOL_VERSION:
            await sock.send_text(json.dumps({"type": "error", "error": "unsupported protocol"}))
            raise ChannelError("bad hello")
        peer = trust.get(str(msg.get("device_id")))
        if not peer:
            await sock.send_text(json.dumps({"type": "error", "error": "device is not paired"}))
            raise ChannelError("unknown device")
        nonce_s = random_nonce()
        await sock.send_text(json.dumps({"type": "hello", "v": PROTOCOL_VERSION, "device_id": identity.device_id, "nonce": b64e(nonce_s)}))
        link = identity.link_key_with(peer.device_id, peer.public_bytes)
        cipher = SessionCipher.derive(link, b64d(msg["nonce"]), nonce_s, is_client=False)
        ch = cls(sock, cipher, peer.device_id)
        auth, _ = await ch.recv(HANDSHAKE_TIMEOUT)  # raises if the client lacks the link key
        if auth.get("type") != "auth":
            raise ChannelError("expected auth")
        await ch.send({"type": "auth_ok", **hello_extra})
        return ch, auth
