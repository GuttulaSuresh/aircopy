"""Localhost-only control API + dashboard (127.0.0.1:local_port).

Defences against other websites driving this API from the user's browser:
* bound to 127.0.0.1 only
* Host header must be localhost/127.0.0.1 (blocks DNS rebinding)
* state-changing requests need the custom ``X-AirCopy`` header, which a
  cross-origin page can't send without a CORS preflight we never approve
* WebSocket and stream Origins must be local
"""
from __future__ import annotations

import asyncio
import io
import platform
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from ..clipboard.item import ClipItem
from ..gestures.types import Gesture, GestureEvent
from ..security.pairing import PairingError, build_pair_uri, parse_pair_uri

WEB_DIST = Path(__file__).resolve().parent.parent / "web" / "dist"
_LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]"}


def _origin_ok(origin: str | None) -> bool:
    if not origin:
        return True
    try:
        host = origin.split("://", 1)[1].split("/", 1)[0].rsplit(":", 1)[0]
    except IndexError:
        return False
    return host in _LOCAL_HOSTS


def create_local_app(agent) -> FastAPI:
    app = FastAPI(title="AirCopy local API", docs_url="/api/docs" if agent.dev else None, redoc_url=None)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        host = (request.headers.get("host") or "").rsplit(":", 1)[0]
        if host not in _LOCAL_HOSTS:
            return JSONResponse({"detail": "forbidden host"}, status_code=403)
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            if request.headers.get("x-aircopy") != "1" or not _origin_ok(request.headers.get("origin")):
                return JSONResponse({"detail": "missing X-AirCopy header"}, status_code=403)
        return await call_next(request)

    c = agent.coordinator

    # ---- state ----------------------------------------------------------
    @app.get("/api/state")
    async def state():
        return agent.snapshot()

    @app.get("/api/devices")
    async def devices():
        return agent.devices()

    @app.delete("/api/devices/{device_id}")
    async def unpair(device_id: str):
        if not agent.trust.remove(device_id):
            raise HTTPException(404, "unknown device")
        agent.bus.emit("devices_changed")
        return {"ok": True}

    # ---- pairing --------------------------------------------------------
    @app.post("/api/pair/open")
    async def pair_open():
        w = agent.pairing.open_window()
        agent.bus.emit("pairing_open", expires_in=int(w.expires_at - time.time()))
        return {"code": w.code, "uri": agent.pair_uri(w.code), "expires_at": w.expires_at, "host": agent.ip, "port": agent.cfg.peer_port}

    @app.post("/api/pair/close")
    async def pair_close():
        agent.pairing.close_window()
        return {"ok": True}

    @app.get("/api/pair/qr.png")
    async def pair_qr():
        w = agent.pairing.window
        if not w:
            raise HTTPException(404, "pairing is not open")
        import qrcode

        img = qrcode.make(agent.pair_uri(w.code), box_size=8, border=2)
        buf = io.BytesIO()
        img.save(buf, "PNG")
        return Response(buf.getvalue(), media_type="image/png", headers={"Cache-Control": "no-store"})

    @app.post("/api/pair/join")
    async def pair_join(req: Request):
        body = await req.json()
        try:
            if body.get("uri"):
                link = parse_pair_uri(body["uri"])
                res = await agent.join(link["host"], link["port"], link["code"], expected_public_key=link["public_key"])
            else:
                res = await agent.join(str(body["host"]).strip(), int(body.get("port") or agent.cfg.peer_port), str(body["code"]))
        except (PairingError, KeyError, ValueError) as exc:
            raise HTTPException(400, str(exc)) from exc
        return res

    @app.post("/api/pair/scan")
    async def pair_scan():
        if not agent.engine or not agent.engine.running:
            raise HTTPException(409, "camera is off; turn it on to scan a QR code")
        uri = await asyncio.to_thread(agent.engine.scan_qr, 10.0)
        if not uri:
            raise HTTPException(404, "no AirCopy QR code seen; hold the other screen's QR code up to this camera")
        link = parse_pair_uri(uri)
        try:
            return await agent.join(link["host"], link["port"], link["code"], expected_public_key=link["public_key"])
        except PairingError as exc:
            raise HTTPException(400, str(exc)) from exc

    # ---- transfer controls ---------------------------------------------
    @app.post("/api/grab")
    async def grab():
        return await c.grab(trigger="manual")

    @app.post("/api/drop")
    async def drop():
        return await c.drop(trigger="manual")

    @app.post("/api/cancel")
    async def cancel():
        return await c.cancel(reason="dashboard")

    @app.post("/api/confirm")
    async def confirm(req: Request):
        body = await req.json()
        return await c.confirm(bool(body.get("accept")))

    @app.post("/api/send/{device_id}")
    async def send_to(device_id: str):
        if not agent.trust.get(device_id):
            raise HTTPException(404, "unknown device")
        return await c.grab(trigger="api", only_device=device_id, auto_drop=True)

    # ---- settings / history / camera -------------------------------------
    @app.get("/api/settings")
    async def get_settings():
        return agent.cfg.to_dict()

    @app.patch("/api/settings")
    async def patch_settings(req: Request):
        agent.apply_settings(await req.json())
        return agent.cfg.to_dict()

    @app.post("/api/send-edge/{edge}")
    async def send_edge(edge: str):
        """Send the clipboard to the device placed at this edge (the dashboard's arrow buttons)."""
        dev_id = agent.cfg.edge.layout.get(edge, "")
        if not dev_id or not agent.trust.get(dev_id):
            raise HTTPException(400, f"no paired device is set for the {edge} edge")
        item = await asyncio.to_thread(agent.clipboard.read)
        if not item:
            raise HTTPException(409, "your clipboard is empty")
        return await c.grab(trigger="hotkey", item=item, only_device=dev_id, auto_drop=True)

    @app.get("/api/history")
    async def history():
        return agent.history.list()

    @app.delete("/api/history")
    async def clear_history():
        agent.history.clear()
        agent.bus.emit("history_changed")
        return {"ok": True}

    @app.post("/api/camera")
    async def camera(req: Request):
        body = await req.json()
        agent.set_camera(bool(body.get("enabled")))
        return {"ok": True}

    @app.get("/api/camera/stream")
    async def camera_stream(request: Request):
        if not agent.engine:
            raise HTTPException(409, "camera disabled")
        if not _origin_ok(request.headers.get("origin")) or not _origin_ok(request.headers.get("referer")):
            raise HTTPException(403, "forbidden")
        engine = agent.engine

        async def gen():
            engine.preview_clients += 1
            try:
                last = None
                while not await request.is_disconnected():
                    jpg = engine.latest_jpeg()
                    if jpg and jpg is not last:
                        last = jpg
                        yield b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(jpg)).encode() + b"\r\n\r\n" + jpg + b"\r\n"
                    await asyncio.sleep(1 / 20)
            finally:
                engine.preview_clients -= 1

        return StreamingResponse(gen(), media_type="multipart/x-mixed-replace; boundary=frame", headers={"Cache-Control": "no-store"})

    # ---- live events ------------------------------------------------------
    @app.websocket("/api/events")
    async def events(ws: WebSocket):
        if not _origin_ok(ws.headers.get("origin")):
            await ws.close(code=4403)
            return
        await ws.accept()
        q = agent.bus.subscribe()
        try:
            await ws.send_json({"type": "hello", "state": agent.snapshot()})
            while True:
                ev = await q.get()
                await ws.send_json(ev)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            agent.bus.unsubscribe(q)

    # ---- dev / test hooks ---------------------------------------------------
    if agent.dev:

        @app.post("/api/debug/gesture")
        async def debug_gesture(req: Request):
            body = await req.json()
            ev = GestureEvent(Gesture(body["gesture"]), 1.0, after_closed=bool(body.get("after_closed", True)), source="simulated")
            agent.bus.emit("gesture", **ev.to_dict())
            await c.handle_gesture(ev)
            return {"ok": True, **c.status()}

        @app.post("/api/debug/edge-drop")
        async def debug_edge_drop(req: Request):
            """Simulate content dropped on the edge panel (no mouse hook or window needed)."""
            body = await req.json()
            dev_id = agent.cfg.edge.layout.get(body.get("edge", ""), "")
            if not dev_id or not agent.trust.get(dev_id):
                raise HTTPException(400, "no paired device is set for that edge")
            if body.get("paths"):
                item = ClipItem.from_paths(body["paths"])
            else:
                item = ClipItem.from_text(body.get("text", ""))
            return await c.grab(trigger="edge", item=item, only_device=dev_id, auto_drop=True)

        @app.post("/api/debug/sync-tick")
        async def debug_sync_tick():
            return {"reached": await agent.clipsync.tick()}

        @app.get("/api/debug/clipboard")
        async def debug_clip_get():
            item = agent.clipboard.read()
            return {"item": None if not item else item.to_meta() | {"text": item.text}, "paths": getattr(agent.clipboard, "written_paths", [])}

        @app.post("/api/debug/clipboard")
        async def debug_clip_set(req: Request):
            body = await req.json()
            if body.get("paths"):
                item = ClipItem.from_paths(body["paths"])
            else:
                item = ClipItem.from_text(body.get("text", ""), html=body.get("html"))
            agent.clipboard.write(item)
            return {"ok": True}

    # ---- dashboard ------------------------------------------------------
    if (WEB_DIST / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        async def spa(path: str):
            f = WEB_DIST / path
            if path and f.is_file() and WEB_DIST in f.resolve().parents:
                return FileResponse(f)
            return FileResponse(WEB_DIST / "index.html", headers={"Cache-Control": "no-store"})

    else:

        @app.get("/", include_in_schema=False)
        async def no_ui():
            return HTMLResponse(
                "<h2>AirCopy agent is running</h2><p>The dashboard has not been built. Run <code>npm install && npm run build</code> "
                "in <code>ui/</code>, or use the API at <code>/api/state</code>.</p>"
            )

    return app
