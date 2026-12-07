"""Outbound connections: pairing requests and authenticated peer channels."""
from __future__ import annotations

import asyncio
import hashlib
import logging

import httpx
import websockets

from ..security.crypto import b64d, b64e, constant_time_eq, fingerprint, link_key, safety_number
from ..security.pairing import PairingError, make_proof
from .channel import MAX_FRAME, ChannelError, SecureChannel, WebsocketsSocket

log = logging.getLogger("aircopy.transfer")
CONNECT_TIMEOUT = 3.0


def relay_token(public_key: bytes) -> str:
    return hashlib.sha256(b"aircopy-relay|" + public_key).hexdigest()[:32]


async def _ws(url: str):
    return await asyncio.wait_for(
        websockets.connect(url, max_size=MAX_FRAME + 1024, open_timeout=CONNECT_TIMEOUT, ping_interval=20, proxy=None),
        CONNECT_TIMEOUT + 1,
    )


async def open_channel(identity, trust, peer, hello_extra: dict, relay_url: str = "") -> tuple[SecureChannel, dict]:
    """Connect to a paired device directly, falling back to the relay if configured."""
    errors = []
    if peer.host and peer.port:
        host = f"[{peer.host}]" if ":" in peer.host else peer.host
        try:
            conn = await _ws(f"ws://{host}:{peer.port}/peer")
            return await SecureChannel.client_handshake(WebsocketsSocket(conn, peer.host), identity, trust, peer.device_id, hello_extra)
        except (OSError, asyncio.TimeoutError, ChannelError, websockets.WebSocketException) as exc:
            errors.append(f"direct: {exc}")
    if relay_url:
        try:
            conn = await _ws(relay_url.rstrip("/") + "/connect/" + relay_token(peer.public_bytes))
            return await SecureChannel.client_handshake(WebsocketsSocket(conn, "relay"), identity, trust, peer.device_id, hello_extra)
        except (OSError, asyncio.TimeoutError, ChannelError, websockets.WebSocketException) as exc:
            errors.append(f"relay: {exc}")
    raise ChannelError("; ".join(errors) or "no address known for device")


async def pair_with(
    host: str,
    port: int,
    code: str,
    identity,
    trust,
    my_name: str,
    my_port: int,
    my_platform: str,
    expected_public_key: bytes | None = None,
) -> dict:
    """Joiner side of pairing (see security/pairing.py for the protocol)."""
    h = f"[{host}]" if ":" in host else host
    base = f"http://{h}:{port}"
    async with httpx.AsyncClient(timeout=5.0, trust_env=False) as client:
        try:
            info = (await client.get(f"{base}/pair/info")).json()
        except (httpx.HTTPError, ValueError) as exc:
            raise PairingError(f"could not reach {host}:{port} ({exc.__class__.__name__})") from exc
        host_id = info["device_id"]
        host_pub = b64d(info["public_key"])
        if expected_public_key is not None and not constant_time_eq(host_pub, expected_public_key):
            raise PairingError("public key does not match the QR code; possible interception, pairing aborted")
        link = link_key(identity.private_key, host_pub, identity.device_id, host_id)
        proof = make_proof("joiner", link, code, identity.device_id, host_id, identity.public_bytes, host_pub)
        r = await client.post(
            f"{base}/pair/request",
            json={
                "device_id": identity.device_id,
                "name": my_name,
                "public_key": b64e(identity.public_bytes),
                "port": my_port,
                "platform": my_platform,
                "proof": proof,
            },
        )
        if r.status_code != 200:
            try:
                detail = r.json().get("detail", r.text)
            except ValueError:
                detail = r.text
            raise PairingError(str(detail))
        host_proof = b64d(r.json()["proof"])
    expected = b64d(make_proof("host", link, code, identity.device_id, host_id, identity.public_bytes, host_pub))
    if not constant_time_eq(host_proof, expected):
        raise PairingError("host failed to prove the pairing code")
    dev = trust.add(host_id, info.get("name", host_id), host_pub, host=host, port=port, platform=info.get("platform", ""))
    return {
        "device_id": dev.device_id,
        "name": dev.name,
        "fingerprint": fingerprint(host_pub),
        "safety_number": safety_number(identity.public_bytes, host_pub),
    }
