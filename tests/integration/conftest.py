import asyncio
import socket

import httpx
import pytest

from aircopy.app import Agent
from aircopy.config import Config


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


async def wait_port(port: int, timeout=5.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        try:
            r, w = await asyncio.open_connection("127.0.0.1", port)
            w.close()
            return
        except OSError:
            if asyncio.get_running_loop().time() > deadline:
                raise
            await asyncio.sleep(0.05)


class Running:
    def __init__(self, agent: Agent, task: asyncio.Task):
        self.agent = agent
        self.task = task
        self.api = httpx.AsyncClient(base_url=f"http://127.0.0.1:{agent.cfg.local_port}", headers={"X-AirCopy": "1"}, timeout=15, trust_env=False)

    @property
    def c(self):
        return self.agent.coordinator

    async def gesture(self, g: str, after_closed=True):
        r = await self.api.post("/api/debug/gesture", json={"gesture": g, "after_closed": after_closed})
        r.raise_for_status()
        return r.json()

    async def stop(self):
        await self.api.aclose()
        self.agent.request_stop()
        await asyncio.wait_for(self.task, 10)


@pytest.fixture
async def make_agent(tmp_path):
    started: list[Running] = []

    async def _make(name: str, relay_url: str = "") -> Running:
        cfg = Config.load(tmp_path / name)
        cfg.device_name = name
        cfg.peer_port, cfg.local_port = free_port(), free_port()
        cfg.transfer.receive_dir = str(tmp_path / name / "received")
        cfg.transfer.auto_copy_selection = False
        cfg.privacy.camera_enabled = False
        agent = Agent(cfg, clipboard="memory", camera=False, keys=False, discovery=False, overlay=False, dev=True, relay_url=relay_url, bind_host="127.0.0.1", edge=False)
        task = asyncio.create_task(agent.run())
        await wait_port(cfg.peer_port)
        await wait_port(cfg.local_port)
        r = Running(agent, task)
        started.append(r)
        return r

    yield _make
    for r in started:
        try:
            await r.stop()
        except Exception:
            pass


async def pair(a: Running, b: Running) -> dict:
    """B joins A using A's pairing code (what a user types)."""
    code = (await a.api.post("/api/pair/open")).json()["code"]
    r = await b.api.post("/api/pair/join", json={"host": "127.0.0.1", "port": a.agent.cfg.peer_port, "code": code})
    assert r.status_code == 200, r.text
    await b.c.ping_all()
    await a.c.ping_all()
    return r.json()


async def eventually(pred, timeout=5.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while not pred():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.05)
