"""Optional relay for devices on different networks.

The relay only forwards opaque WebSocket frames. AirCopy's channel is
end-to-end encrypted and authenticated with the pairing keys, so the relay
cannot read or modify content. A relay *can* drop traffic or see timing and
sizes; run your own (``aircopy relay``) behind TLS (wss://) for internet use.

    listener  --ws /listen/{token}-->   relay   (persistent; token = hash of pubkey)
    connector --ws /connect/{token}-->  relay -> listener: {"type":"incoming","conn":id}
    listener  --ws /accept/{id}----->   relay   pipes connector <-> acceptor
"""
from __future__ import annotations

import asyncio
import json
import logging
import secrets

import websockets
from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from .channel import MAX_FRAME, WebsocketsSocket
from .peer_client import relay_token

log = logging.getLogger("aircopy.relay")


def create_relay_app() -> FastAPI:
    app = FastAPI(title="AirCopy relay")
    listeners: dict[str, WebSocket] = {}
    pending: dict[str, asyncio.Future] = {}

    @app.get("/health")
    async def health():
        return {"ok": True, "listeners": len(listeners)}

    @app.websocket("/listen/{token}")
    async def listen(ws: WebSocket, token: str):
        await ws.accept()
        old = listeners.get(token)
        listeners[token] = ws
        if old:
            await old.close()
        try:
            while True:
                await ws.receive_text()  # keepalives
        except WebSocketDisconnect:
            pass
        finally:
            if listeners.get(token) is ws:
                listeners.pop(token, None)

    @app.websocket("/connect/{token}")
    async def connect(ws: WebSocket, token: str):
        await ws.accept()
        lst = listeners.get(token)
        if not lst:
            await ws.close(code=4404)
            return
        conn_id = secrets.token_urlsafe(16)
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        pending[conn_id] = fut
        try:
            await lst.send_text(json.dumps({"type": "incoming", "conn": conn_id}))
            acceptor: WebSocket = await asyncio.wait_for(fut, 10)
        except Exception:
            await ws.close(code=4408)
            return
        finally:
            pending.pop(conn_id, None)
        await _pipe(ws, acceptor)

    @app.websocket("/accept/{conn_id}")
    async def accept(ws: WebSocket, conn_id: str):
        await ws.accept()
        fut = pending.get(conn_id)
        if not fut or fut.done():
            await ws.close(code=4404)
            return
        done = asyncio.Event()
        ws.state.done = done
        fut.set_result(ws)
        await done.wait()  # the connect handler owns the pipe

    async def _pipe(a: WebSocket, b: WebSocket):
        async def pump(src: WebSocket, dst: WebSocket):
            while True:
                msg = await src.receive()
                if msg["type"] == "websocket.disconnect":
                    break
                if msg.get("bytes") is not None:
                    await dst.send_bytes(msg["bytes"])
                elif msg.get("text") is not None:
                    await dst.send_text(msg["text"])

        tasks = [asyncio.create_task(pump(a, b)), asyncio.create_task(pump(b, a))]
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for t in tasks:
            t.cancel()
        for w in (a, b):
            try:
                await w.close()
            except Exception:
                pass
        getattr(b.state, "done", asyncio.Event()).set()

    return app


class RelayListener:
    """Agent side: keep a listening connection to the relay and accept peers."""

    def __init__(self, relay_url: str, public_key: bytes, on_socket):
        self.url = relay_url.rstrip("/")
        self.token = relay_token(public_key)
        self.on_socket = on_socket  # async callable(RawSocket)
        self.connected = False
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()

    async def _run(self) -> None:
        backoff = 1.0
        while True:
            try:
                async with websockets.connect(f"{self.url}/listen/{self.token}", ping_interval=20, proxy=None) as ctl:
                    self.connected, backoff = True, 1.0
                    async for raw in ctl:
                        msg = json.loads(raw)
                        if msg.get("type") == "incoming":
                            asyncio.create_task(self._accept(msg["conn"]))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.debug("relay listener: %s", exc)
            self.connected = False
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 30)

    async def _accept(self, conn_id: str) -> None:
        try:
            conn = await websockets.connect(f"{self.url}/accept/{conn_id}", max_size=MAX_FRAME + 1024, proxy=None)
        except Exception as exc:
            log.debug("relay accept failed: %s", exc)
            return
        try:
            await self.on_socket(WebsocketsSocket(conn, "relay"))
        finally:
            await conn.close()
