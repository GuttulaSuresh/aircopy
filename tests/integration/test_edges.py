"""Screen-edge sends, shortcuts and clipboard sharing between real agents."""
import asyncio
import os

from aircopy.clipboard.item import ClipItem
from aircopy.edge.service import EdgeService
from tests.integration.conftest import eventually, pair


def place(agent_run, edge, other_run):
    agent_run.agent.cfg.update({"edge": {"layout": {edge: other_run.agent.identity.device_id}}})


async def test_edge_drop_text_lands_on_target_clipboard(make_agent):
    a, b = await make_agent("Mac"), await make_agent("PC")
    await pair(a, b)
    place(a, "right", b)
    r = await a.api.post("/api/debug/edge-drop", json={"edge": "right", "text": "notes from the Mac"})
    assert r.json()["reached"] == ["PC"]
    await eventually(lambda: (b.agent.clipboard.read() or ClipItem("text")).text == "notes from the Mac")
    # a push never shows up as "ready to drop" and never as "holding"
    assert b.c.status()["incoming"] is None and a.c.status()["holding"] is None
    await eventually(lambda: any(h["direction"] == "sent" for h in a.agent.history.list()))
    assert b.agent.history.list()[0]["direction"] == "received"


async def test_edge_drop_folder_streams_with_progress(make_agent, tmp_path):
    a, b = await make_agent("Mac"), await make_agent("PC")
    await pair(a, b)
    place(a, "right", b)
    a.agent.cfg.transfer.chunk_bytes = 64 * 1024
    folder = tmp_path / "Shots"
    folder.mkdir()
    blob = os.urandom(3 * 1024 * 1024)
    (folder / "one.png").write_bytes(blob)
    await a.api.post("/api/debug/edge-drop", json={"edge": "right", "paths": [str(folder)]})
    recv = tmp_path / "PC" / "received" / "Shots" / "one.png"
    await eventually(lambda: recv.exists(), timeout=15)
    assert recv.read_bytes() == blob
    prog_b = [e for e in b.agent.bus.recent if e["type"] == "progress"]
    prog_a = [e for e in a.agent.bus.recent if e["type"] == "progress"]
    assert prog_b and prog_b[-1]["done"] == prog_b[-1]["total"] == len(blob)
    assert prog_a and prog_a[-1]["direction"] == "send" and prog_a[-1]["done"] == len(blob)
    assert b.agent.clipboard.written_paths == [str(recv.parent)]


async def test_several_edge_sends_in_a_row_all_arrive(make_agent, tmp_path):
    a, b = await make_agent("Mac"), await make_agent("PC")
    await pair(a, b)
    place(a, "right", b)
    files = []
    for i in range(3):
        f = tmp_path / f"doc{i}.bin"
        f.write_bytes(os.urandom(700_000))  # above the inline limit: each one is pulled
        files.append(f)
    await asyncio.gather(*(a.api.post("/api/debug/edge-drop", json={"edge": "right", "paths": [str(f)]}) for f in files))
    recv = tmp_path / "PC" / "received"
    await eventually(lambda: all((recv / f.name).exists() for f in files), timeout=15)
    for f in files:
        assert (recv / f.name).read_bytes() == f.read_bytes()
    await eventually(lambda: not a.c.pushes)


async def test_edge_without_device_is_refused(make_agent):
    a = await make_agent("Mac")
    r = await a.api.post("/api/debug/edge-drop", json={"edge": "left", "text": "x"})
    assert r.status_code == 400


async def test_send_edge_endpoint_uses_clipboard(make_agent):
    a, b = await make_agent("Mac"), await make_agent("PC")
    await pair(a, b)
    place(a, "left", b)
    assert (await a.api.post("/api/send-edge/left")).status_code == 409  # empty clipboard
    a.agent.clipboard.write(ClipItem.from_text("via the arrow button"))
    r = await a.api.post("/api/send-edge/left")
    assert r.json()["reached"] == ["PC"]
    await eventually(lambda: (b.agent.clipboard.read() or ClipItem("text")).text == "via the arrow button")


async def test_unreachable_edge_device_is_reported(make_agent):
    a, b = await make_agent("Mac"), await make_agent("PC")
    await pair(a, b)
    place(a, "right", b)
    dev = a.agent.trust.get(b.agent.identity.device_id)
    dev.port = 1  # nothing listens there
    r = (await a.api.post("/api/debug/edge-drop", json={"edge": "right", "text": "x"})).json()
    assert r["ok"] is False and r["failed"][0]["name"] == "PC"
    assert a.agent.history.list()[0]["direction"] == "failed"


async def test_edge_service_wiring_without_hooks(make_agent):
    """Drop and shortcut paths through EdgeService itself (hooks and Tk window stubbed)."""
    a, b = await make_agent("Mac"), await make_agent("PC")
    await pair(a, b)
    place(a, "right", b)
    svc = EdgeService(a.agent, use_hooks=False, use_strip=False)
    svc.start(asyncio.get_running_loop())
    assert svc.active_edges() == {"right"}
    await asyncio.to_thread(svc.dropped, "right", "text", "dropped on the panel")
    await eventually(lambda: (b.agent.clipboard.read() or ClipItem("text")).text == "dropped on the panel")
    a.agent.clipboard.write(ClipItem.from_text("sent by shortcut"))
    await asyncio.to_thread(svc.hotkey, "right")
    await eventually(lambda: (b.agent.clipboard.read() or ClipItem("text")).text == "sent by shortcut")
    await asyncio.to_thread(svc.hotkey, "left")  # nothing placed there
    assert any(e["type"] == "error" and "left edge" in e["message"] for e in a.agent.bus.recent)


async def test_edge_service_mouse_events_drive_the_panel(make_agent):
    a, b = await make_agent("Mac"), await make_agent("PC")
    await pair(a, b)
    place(a, "right", b)
    svc = EdgeService(a.agent, use_hooks=False, use_strip=False)
    svc.start(asyncio.get_running_loop())
    from aircopy.edge.detector import DragEdgeDetector
    from aircopy.edge.geometry import Bounds

    calls = []

    class FakeStrip:
        def show(self, edge, geom, device):
            calls.append(("show", edge, geom, device))

        def hide(self):
            calls.append(("hide",))

    svc.strip, svc.bounds = FakeStrip(), Bounds(0, 0, 1920, 1080)
    svc.detector = DragEdgeDetector(svc.bounds, svc.active_edges)
    left = type("B", (), {"name": "left"})()
    svc._on_click(900, 500, left, True)
    svc._on_move(1400, 500)
    svc._on_move(1919, 600)
    svc._on_click(1850, 600, left, False)
    assert calls[0][0] == "show" and calls[0][1] == "right" and calls[0][3] == "PC"
    assert calls[0][2] == (1730, 460, 190, 280)
    assert calls[-1] == ("hide",)


async def test_clipboard_sharing_and_no_echo(make_agent):
    a, b = await make_agent("Mac"), await make_agent("PC")
    await pair(a, b)
    for r in (a, b):
        r.agent.cfg.edge.clipboard_sync = True
    a.agent.clipboard.write(ClipItem.from_text("shared copy"))
    reached = (await a.api.post("/api/debug/sync-tick")).json()["reached"]
    assert reached == ["PC"]
    assert b.agent.clipboard.read().text == "shared copy"
    # B's own sync loop now sees a changed clipboard, but must not send it back
    assert (await b.api.post("/api/debug/sync-tick")).json()["reached"] == []
    b.agent.coordinator.last_applied_at = 0  # even after the time guard, the content key stops the echo
    b.agent.clipboard.write(ClipItem.from_text("shared copy"))
    assert (await b.api.post("/api/debug/sync-tick")).json()["reached"] == []
    # a genuinely new copy on B does go to A
    b.agent.clipboard.write(ClipItem.from_text("reply from PC"))
    assert (await b.api.post("/api/debug/sync-tick")).json()["reached"] == ["Mac"]
    assert a.agent.clipboard.read().text == "reply from PC"


async def test_clipboard_sharing_respects_settings_and_secrets(make_agent):
    a, b = await make_agent("Mac"), await make_agent("PC")
    await pair(a, b)
    a.agent.cfg.edge.clipboard_sync = True  # B keeps sharing off
    a.agent.clipboard.write(ClipItem.from_text("not wanted on PC"))
    await a.api.post("/api/debug/sync-tick")
    assert b.agent.clipboard.read() is None
    b.agent.cfg.edge.clipboard_sync = True
    a.agent.clipboard.write(ClipItem.from_text("password: hunter2hunter2"))
    assert (await a.api.post("/api/debug/sync-tick")).json()["reached"] == []
    assert b.agent.clipboard.read() is None
    assert any(e["type"] == "sync_skipped" for e in a.agent.bus.recent)
