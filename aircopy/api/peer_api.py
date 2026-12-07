"""LAN-facing server (0.0.0.0:peer_port).

Exposes only what other devices need: public pairing info, the pairing
handshake, and the encrypted peer channel. No clipboard data or controls are
reachable here without a successful authenticated handshake.
"""
from __future__ import annotations

import logging
import platform

from fastapi import FastAPI, HTTPException, Request, WebSocket

from ..security.crypto import b64e
from ..security.pairing import PairingError
from ..transfer.channel import ChannelError, SecureChannel, StarletteSocket

log = logging.getLogger("aircopy.peer")


def create_peer_app(agent) -> FastAPI:
    app = FastAPI(title="AirCopy peer", docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/pair/info")
    async def pair_info():
        return {
            "device_id": agent.identity.device_id,
            "name": agent.cfg.device_name,
            "public_key": b64e(agent.identity.public_bytes),
            "fingerprint": agent.identity.fingerprint,
            "platform": platform.system(),
            "pairing_open": agent.pairing.window is not None,
        }

    @app.post("/pair/request")
    async def pair_request(req: Request):
        body = await req.json()
        try:
            res = agent.pairing.handle_request(body, req.client.host if req.client else "")
        except PairingError as exc:
            agent.bus.emit("pairing_failed", message=str(exc))
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        agent.on_paired(body.get("device_id"))
        return res

    @app.websocket("/peer")
    async def peer(ws: WebSocket):
        await ws.accept()
        await agent.serve_socket(StarletteSocket(ws))

    return app


async def serve_peer_socket(agent, sock) -> None:
    try:
        ch, auth = await SecureChannel.server_handshake(sock, agent.identity, agent.trust, agent.coordinator.hello)
    except (ChannelError, Exception) as exc:  # noqa: BLE001 - any handshake failure closes the socket
        log.debug("peer handshake failed from %s: %s", sock.remote_host, exc)
        await sock.close()
        return
    try:
        await agent.coordinator.handle_channel(ch, auth, sock.remote_host)
    finally:
        await ch.close()
