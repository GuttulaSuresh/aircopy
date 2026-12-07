"""End-to-end: two separate `aircopy run` processes (exactly as a user starts
them), driven through their HTTP APIs and real dashboards.

The camera is replaced by simulated gestures (`--dev`) and the OS clipboard by
an in-memory one, so these run headless in CI. Everything else (pairing,
encryption, LAN transport, the dashboard) is the production code path.
"""
from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

pytestmark = pytest.mark.e2e
ROOT = Path(__file__).resolve().parents[2]


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Proc:
    def __init__(self, tmp: Path, name: str):
        self.peer, self.local = _free_port(), _free_port()
        env = {**os.environ, "AIRCOPY_HOME": str(tmp / name), "PYTHONPATH": str(ROOT)}
        (tmp / name).mkdir(parents=True, exist_ok=True)
        (tmp / name / "config.json").write_text(
            '{"transfer": {"receive_dir": "%s", "auto_copy_selection": false}}' % str(tmp / name / "inbox").replace("\\", "/")
        )
        self.p = subprocess.Popen(
            [sys.executable, "-m", "aircopy", "run", "--name", name, "--peer-port", str(self.peer), "--local-port", str(self.local),
             "--bind", "127.0.0.1", "--no-camera", "--clipboard", "memory", "--no-keys", "--no-discovery", "--no-overlay", "--dev"],
            env=env, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
        self.api = httpx.Client(base_url=f"http://127.0.0.1:{self.local}", headers={"X-AirCopy": "1"}, timeout=15, trust_env=False)
        deadline = time.time() + 20
        while True:
            try:
                if self.api.get("/api/state").status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            if self.p.poll() is not None or time.time() > deadline:
                raise RuntimeError(self.p.stdout.read().decode() if self.p.stdout else "agent failed to start")
            time.sleep(0.2)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.local}/"

    def post(self, path: str, json=None):
        r = self.api.post(path, json=json or {})
        r.raise_for_status()
        return r.json()

    def clipboard(self):
        return self.api.get("/api/debug/clipboard").json()

    def stop(self):
        self.api.close()
        self.p.send_signal(signal.SIGTERM if os.name != "nt" else signal.CTRL_BREAK_EVENT)
        try:
            self.p.wait(10)
        except subprocess.TimeoutExpired:
            self.p.kill()
            raise AssertionError("agent did not shut down on SIGTERM")


@pytest.fixture
def pair_of(tmp_path):
    a, b = Proc(tmp_path, "Laptop-A"), Proc(tmp_path, "Laptop-B")
    code = a.post("/api/pair/open")["code"]
    b.post("/api/pair/join", {"host": "127.0.0.1", "port": a.peer, "code": code})
    deadline = time.time() + 15
    while not all(d["online"] for d in a.api.get("/api/devices").json()["trusted"]):
        assert time.time() < deadline, "devices never came online"
        time.sleep(0.3)
    yield a, b
    a.stop()
    b.stop()


def test_cli_text_flow(pair_of):
    a, b = pair_of
    a.post("/api/debug/clipboard", {"text": "Meeting notes from laptop A"})
    a.post("/api/debug/gesture", {"gesture": "pinch"})
    b.post("/api/debug/gesture", {"gesture": "pinch"})  # carrying
    b.post("/api/debug/gesture", {"gesture": "open_palm"})
    assert b.clipboard()["item"]["text"] == "Meeting notes from laptop A"
    deadline = time.time() + 5
    while a.api.get("/api/state").json()["transfer"]["holding"]:
        assert time.time() < deadline
        time.sleep(0.1)
    assert a.api.get("/api/history").json()[0]["direction"] == "sent"


def test_cli_folder_flow(pair_of, tmp_path):
    a, b = pair_of
    folder = tmp_path / "share" / "Photos"
    folder.mkdir(parents=True)
    for i in range(3):
        (folder / f"img{i}.raw").write_bytes(os.urandom(300_000))
    a.post("/api/debug/clipboard", {"paths": [str(folder)]})
    a.post("/api/debug/gesture", {"gesture": "fist"})
    b.post("/api/debug/gesture", {"gesture": "open_palm"})
    paths = b.clipboard()["paths"]
    assert len(paths) == 1 and Path(paths[0]).name == "Photos"
    for i in range(3):
        assert (Path(paths[0]) / f"img{i}.raw").read_bytes() == (folder / f"img{i}.raw").read_bytes()


def test_dashboard_grab_and_drop(pair_of):
    playwright = pytest.importorskip("playwright.sync_api")
    a, b = pair_of
    a.post("/api/debug/clipboard", {"text": "From the dashboard"})
    with playwright.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except Exception as exc:  # browsers not installed
            pytest.skip(f"chromium unavailable: {exc}")
        pa, pb = browser.new_page(), browser.new_page()
        pa.goto(a.url)
        pb.goto(b.url)
        pa.get_by_role("heading", name="Ready").wait_for()  # camera is off by default
        pa.get_by_role("button", name="Grab clipboard").click()
        pa.get_by_role("heading", name="Holding").wait_for()
        pb.get_by_role("heading", name="Ready to drop").wait_for()
        assert pb.get_by_text("From the dashboard").first.is_visible()
        pb.get_by_role("button", name="Drop here").click()
        pb.get_by_text("Copied “From the dashboard” from Laptop-A").wait_for()
        pa.get_by_role("heading", name="Ready").wait_for(timeout=8000)
        pb.get_by_role("tab", name="History").click()
        pb.get_by_text("Received from Laptop-A").wait_for()
        browser.close()
    assert b.clipboard()["item"]["text"] == "From the dashboard"


def test_dashboard_place_device_and_send_to_edge(pair_of):
    playwright = pytest.importorskip("playwright.sync_api")
    a, b = pair_of
    a.post("/api/debug/clipboard", {"text": "sent to the right edge"})
    with playwright.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except Exception as exc:
            pytest.skip(f"chromium unavailable: {exc}")
        page = browser.new_page()
        page.goto(a.url)
        page.get_by_role("tab", name="Screen edges").click()
        page.get_by_label("Device at the right edge").select_option(label="Laptop-B")
        page.get_by_role("button", name="Send clipboard to Laptop-B").click()
        page.get_by_text("Sent to Laptop-B").or_(page.get_by_text("Sending “sent to the right edge” to Laptop-B")).first.wait_for()
        browser.close()
    deadline = time.time() + 8
    while (b.clipboard()["item"] or {}).get("text") != "sent to the right edge":
        assert time.time() < deadline, "text never arrived on B"
        time.sleep(0.2)
    layout = a.api.get("/api/settings").json()["edge"]["layout"]
    assert layout["right"] and not layout["left"]
