"""Shell (tray + edge glow): event mapping, drag proximity, connect sync, scene rendering."""
import os

import pytest

from aircopy.edge.geometry import Bounds
from aircopy.shell.bridge import BIG_BYTES, ShellBridge, map_event, proximity

EDGE = {"PC": "right", "Mac": "left"}.get


def cmds(ev):
    return [c for c, _ in map_event(ev, EDGE)]


def test_send_flow_maps_to_stream_progress_and_sent():
    s = map_event({"type": "sending", "offer_id": "o1", "to": ["PC"], "meta": {"summary": "Report.pdf", "size": 5 * BIG_BYTES}, "total": 5 * BIG_BYTES}, EDGE)
    assert s == [("send", {"edge": "right", "offer_id": "o1", "to": "PC", "summary": "Report.pdf", "total": 5 * BIG_BYTES, "big": True})]
    assert map_event({"type": "progress", "offer_id": "o1", "done": 5, "total": 10}, EDGE) == [("progress", {"offer_id": "o1", "done": 5, "total": 10})]
    assert cmds({"type": "delivered", "offer_id": "o1", "to": "PC", "meta": {}}) == ["sent"]


def test_small_send_has_no_progress_bar():
    (_, a), = map_event({"type": "sending", "offer_id": "o", "to": ["PC"], "meta": {"summary": "hi", "size": 2}, "total": 2}, EDGE)
    assert a["big"] is False


def test_unreachable_send_warns_instead_of_animating():
    (c, a), = map_event({"type": "sending", "offer_id": "o", "to": [], "failed": [{"name": "PC", "error": "x"}], "meta": {}}, EDGE)
    assert c == "warn" and "PC" in a["title"] and a["edge"] == "right"


def test_receive_and_push_arrival():
    (c, a), = map_event({"type": "receiving", "offer_id": "o", "source": "Mac", "meta": {"summary": "x"}, "total": 3}, EDGE)
    assert c == "receive" and a["edge"] == "left" and a["source"] == "Mac"
    assert cmds({"type": "dropped", "push": True, "source": "Mac", "meta": {}}) == ["arrived"]
    # a gesture drop also clears the "open your hand" card
    assert cmds({"type": "dropped", "push": False, "source": "Mac", "meta": {}, "auto_pasted": True}) == ["clear", "arrived"]


def test_gesture_flow_and_noise():
    assert cmds({"type": "grabbed", "reached": ["PC"], "meta": {"summary": "x"}}) == ["copied"]
    assert cmds({"type": "grabbed", "reached": [], "meta": {}}) == ["warn"]
    assert cmds({"type": "offer_received", "source": "Mac", "meta": {"summary": "x"}}) == ["incoming"]
    for t in ("offer_withdrawn", "offer_expired", "expired", "cancelled"):
        assert cmds({"type": t}) == ["clear"]
    # silent by design: clipboard sync, camera frames, history
    for t in ("clipboard_synced", "camera", "history_changed", "edge_status"):
        assert cmds({"type": t}) == []


def test_long_summaries_are_trimmed():
    (_, a), = map_event({"type": "sending", "offer_id": "o", "to": ["PC"], "meta": {"summary": "x" * 200}, "total": 1}, EDGE)
    assert len(a["summary"]) <= 48


def test_proximity_grows_toward_the_edge_and_ignores_unused_edges():
    b = Bounds(0, 0, 1920, 1080)
    assert proximity(960, 540, b, {"right"}) is None
    far = proximity(1920 - 300, 400, b, {"right"})
    near = proximity(1920 - 10, 400, b, {"right"})
    assert far and near and near[1] > far[1] and near[0] == "right" and near[2] == 400
    assert proximity(5, 400, b, {"right"}) is None  # left edge has no device


# ---- bridge with fakes -------------------------------------------------------
class FakeClient:
    def __init__(self):
        self.sent = []
        self.trays = []

    def fx(self, cmd, args=None):
        self.sent.append((cmd, dict(args or {})))

    def tray(self, **s):
        self.trays.append(s)


class Dev:
    def __init__(self, i, n):
        self.device_id, self.name = i, n


class FakeAgent:
    def __init__(self):

        self.cfg = type("C", (), {})()
        self.cfg.edge = type("E", (), {"layout": {"right": "pc", "left": "", "top": "", "bottom": ""}, "enabled": True})()
        self.cfg.device_name = "Mac"
        self.online = set()
        devs = {"pc": Dev("pc", "PC")}
        self.trust = type("T", (), {"all": lambda s: list(devs.values()), "get": lambda s, i: devs.get(i)})()
        fx_calls = self.fx_calls = []

        async def send_fx(dev, what):
            fx_calls.append((dev, what))

        self.coordinator = type("Co", (), {"is_online": lambda s, i: i in self.online, "send_fx": staticmethod(send_fx)})()


async def test_coming_online_plays_connect_once_and_tells_the_peer():
    import asyncio

    ag, cl = FakeAgent(), FakeClient()
    br = ShellBridge(ag, cl)
    br.loop = asyncio.get_running_loop()
    ag.online.add("pc")
    br.on_event({"type": "devices_changed"})
    await asyncio.sleep(0)
    assert ("connect", {"device": "pc", "name": "PC", "edge": "right"}) in cl.sent
    assert ag.fx_calls == [("pc", "connect")]
    # the peer's own announcement a moment later doesn't replay it
    br.on_event({"type": "peer_fx", "what": "connect", "device_id": "pc"})
    assert [c for c, _ in cl.sent].count("connect") == 1
    assert cl.trays[-1]["devices"] == [{"name": "PC", "online": True, "edge": "right"}]
    ag.online.clear()
    br.on_event({"type": "devices_changed"})
    assert cl.sent[-1][0] == "disconnect"


def test_drag_glow_is_throttled_and_ends():
    ag, cl = FakeAgent(), FakeClient()
    br = ShellBridge(ag, cl)
    b = Bounds(0, 0, 1920, 1080)
    br.drag_move(1900, 300, b, {"right"})
    br.drag_move(1901, 300, b, {"right"})  # same frame: dropped
    assert [c for c, _ in cl.sent] == ["proximity"]
    br.drag_end()
    assert cl.sent[-1][0] == "proximity_end"


# ---- scene renders offscreen -------------------------------------------------
@pytest.fixture(scope="module")
def qapp():
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QGuiApplication

    return QGuiApplication.instance() or QGuiApplication([])


@pytest.mark.parametrize("reduced", [False, True])
def test_scene_full_story_renders_and_goes_idle(qapp, reduced):
    from PySide6.QtGui import QImage, QPainter

    from aircopy.shell.scene import Scene

    sc = Scene({"right"}, reduced_motion=reduced)
    img = QImage(1280, 800, QImage.Format_ARGB32_Premultiplied)
    t = 100.0
    story = [
        ("connect", {"edge": "right", "device": "pc", "name": "PC"}),
        ("proximity", {"edge": "right", "level": 0.8}),
        ("send", {"edge": "right", "offer_id": "o", "to": "PC", "summary": "Report.pdf", "total": 9_000_000, "big": True}),
        ("progress", {"offer_id": "o", "done": 4_500_000, "total": 9_000_000}),
        ("sent", {"offer_id": "o", "to": "PC", "summary": "Report.pdf"}),
        ("copied", {"detail": "x"}), ("clear", {}),
        ("warn", {"edge": "right", "title": "t", "message": "m"}),
        ("disconnect", {"device": "pc", "name": "PC"}),
    ]
    for cmd, args in story:
        sc.handle(cmd, args, t, size=(1280, 800))
        for _ in range(3):
            t += 0.1
            img.fill(0)
            p = QPainter(img)
            sc.paint(p, 1280, 800, t)
            p.end()
    assert sc.busy(t)
    t += 60
    assert not sc.busy(t) and not sc.visible(t)  # nothing left: the window hides, zero repaints


def test_scene_ignores_edges_this_screen_does_not_own(qapp):
    from aircopy.shell.scene import ConnectGlow, Scene

    sc = Scene({"left"})
    sc.primary = False
    sc.handle("connect", {"edge": "right", "device": "pc", "name": "PC"}, 1.0)
    assert not any(isinstance(e, ConnectGlow) for e in sc.effects)
