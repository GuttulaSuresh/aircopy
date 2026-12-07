"""Real agents, real transfer: the animations each laptop would play, in order."""
import asyncio

from aircopy.shell.bridge import ShellBridge
from tests.integration.conftest import eventually, pair


class Rec:
    def __init__(self):
        self.sent, self.trays = [], []

    def fx(self, cmd, args=None):
        self.sent.append((cmd, dict(args or {})))

    def tray(self, **s):
        self.trays.append(s)

    def names(self):
        return [c for c, _ in self.sent]


def attach(run):
    rec = Rec()
    br = ShellBridge(run.agent, rec)
    br.start(asyncio.get_running_loop())
    run.agent.shell_bridge = br
    return rec


async def test_edge_send_animates_on_both_laptops(make_agent):
    a, b = await make_agent("Mac"), await make_agent("PC")
    await pair(a, b)
    a.agent.cfg.update({"edge": {"layout": {"right": b.agent.identity.device_id}}})
    b.agent.cfg.update({"edge": {"layout": {"left": a.agent.identity.device_id}}})
    ra, rb = attach(a), attach(b)
    await a.api.post("/api/debug/edge-drop", json={"edge": "right", "text": "hello PC"})
    await eventually(lambda: "sent" in ra.names() and "arrived" in rb.names())
    send = dict(ra.sent)["send"]
    assert send["edge"] == "right" and send["to"] == "PC"
    recv = dict(rb.sent)["receive"]
    assert recv["edge"] == "left" and recv["source"] == "Mac"
    assert ra.names().index("send") < ra.names().index("sent")
    assert rb.names().index("receive") < rb.names().index("arrived")


async def test_connect_glow_is_mirrored_to_the_peer(make_agent):
    a, b = await make_agent("Mac"), await make_agent("PC")
    await pair(a, b)
    b.agent.cfg.update({"edge": {"layout": {"left": a.agent.identity.device_id}}})
    rb = attach(b)
    await a.c.send_fx(b.agent.identity.device_id, "connect")
    await eventually(lambda: "connect" in rb.names())
    assert dict(rb.sent)["connect"] == {"device": a.agent.identity.device_id, "name": "Mac", "edge": "left"}
