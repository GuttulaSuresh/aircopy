"""Two (or three) real agents talking over loopback with simulated gestures."""
import asyncio
import io
import socket

import pytest
from PIL import Image

from aircopy.clipboard.item import ClipItem
from aircopy.security.crypto import safety_number
from tests.integration.conftest import eventually, free_port, pair, wait_port


async def test_pairing_establishes_mutual_trust(make_agent):
    a, b = await make_agent("Laptop-A"), await make_agent("Laptop-B")
    res = await pair(a, b)
    assert res["name"] == "Laptop-A"
    assert a.agent.trust.get(b.agent.identity.device_id)
    assert b.agent.trust.get(a.agent.identity.device_id)
    assert res["safety_number"] == safety_number(a.agent.identity.public_bytes, b.agent.identity.public_bytes)
    devs = (await a.api.get("/api/devices")).json()["trusted"]
    assert devs[0]["name"] == "Laptop-B" and devs[0]["online"] is True


async def test_wrong_code_rejected(make_agent):
    a, b = await make_agent("A"), await make_agent("B")
    await a.api.post("/api/pair/open")
    r = await b.api.post("/api/pair/join", json={"host": "127.0.0.1", "port": a.agent.cfg.peer_port, "code": "ZZZZ-ZZZZ"})
    assert r.status_code == 400 and "wrong pairing code" in r.text
    assert not b.agent.trust.all()


async def test_qr_uri_pairing_and_key_pinning(make_agent):
    a, b = await make_agent("A"), await make_agent("B")
    uri = (await a.api.post("/api/pair/open")).json()["uri"]
    tampered = uri.replace("k=", "k=AAAA")[: len(uri)]
    r = await b.api.post("/api/pair/join", json={"uri": tampered})
    assert r.status_code == 400
    r = await b.api.post("/api/pair/join", json={"uri": uri})
    assert r.status_code == 200, r.text


async def test_pinch_carry_release_text(make_agent):
    a, b = await make_agent("A"), await make_agent("B")
    await pair(a, b)
    a.agent.clipboard.write(ClipItem.from_text("Hello from A"))

    res = await a.gesture("pinch")  # grab on A
    assert res["holding"] is not None
    assert b.c.status()["incoming"]["meta"]["summary"] == "Hello from A"

    res = await b.gesture("pinch")  # hand arrives at B still pinched -> carrying, not a new grab
    assert res["holding"] is None

    await b.gesture("open_palm", after_closed=True)  # release on B
    assert b.agent.clipboard.read().text == "Hello from A"
    await eventually(lambda: a.c.outgoing is None)  # A learned it was consumed
    assert any(e["direction"] == "sent" for e in a.agent.history.list())
    assert any(e["direction"] == "received" for e in b.agent.history.list())


async def test_rich_text_preserved(make_agent):
    a, b = await make_agent("A"), await make_agent("B")
    await pair(a, b)
    a.agent.clipboard.write(ClipItem.from_text("bold", html="<b>bold</b>", rtf=r"{\rtf1 \b bold\b0}"))
    await a.gesture("pinch")
    await b.gesture("open_palm")
    got = b.agent.clipboard.read()
    assert got.kind == "rich_text" and got.html == "<b>bold</b>" and got.rtf.startswith("{\\rtf1")


async def test_unarmed_open_palm_does_not_paste(make_agent):
    a, b = await make_agent("A"), await make_agent("B")
    await pair(a, b)
    a.agent.clipboard.write(ClipItem.from_text("x"))
    await a.gesture("pinch")
    await b.gesture("open_palm", after_closed=False)
    assert b.agent.clipboard.read() is None
    assert b.c.status()["incoming"] is not None  # still waiting


async def test_release_over_source_cancels(make_agent):
    a, b = await make_agent("A"), await make_agent("B")
    await pair(a, b)
    a.agent.clipboard.write(ClipItem.from_text("keep me here"))
    await a.gesture("pinch")
    await a.gesture("open_palm")
    assert a.c.outgoing is None
    await eventually(lambda: b.c.status()["incoming"] is None)


async def test_swipe_cancel(make_agent):
    a, b = await make_agent("A"), await make_agent("B")
    await pair(a, b)
    a.agent.clipboard.write(ClipItem.from_text("never mind"))
    await a.gesture("pinch")
    await a.gesture("swipe_left")
    await eventually(lambda: b.c.status()["incoming"] is None)


async def test_large_text_is_pulled(make_agent):
    a, b = await make_agent("A"), await make_agent("B")
    await pair(a, b)
    big = "lorem ipsum " * 100_000  # 1.2 MB > inline limit
    a.agent.clipboard.write(ClipItem.from_text(big))
    await a.gesture("pinch")
    assert b.c.fresh_incoming().inline is None
    await b.gesture("open_palm")
    assert b.agent.clipboard.read().text == big


async def test_image_transfer(make_agent):
    a, b = await make_agent("A"), await make_agent("B")
    await pair(a, b)
    buf = io.BytesIO()
    Image.new("RGBA", (64, 32), (255, 0, 0, 128)).save(buf, "PNG")
    a.agent.clipboard.write(ClipItem(kind="image", image_png=buf.getvalue()))
    await a.gesture("fist")
    await b.gesture("open_palm")
    got = b.agent.clipboard.read()
    assert got.kind == "image" and Image.open(io.BytesIO(got.image_png)).size == (64, 32)


async def test_files_and_folders(make_agent, tmp_path):
    a, b = await make_agent("A"), await make_agent("B")
    await pair(a, b)
    a.agent.cfg.transfer.chunk_bytes = 64 * 1024  # force multiple chunks
    src = tmp_path / "src" / "Project"
    (src / "docs").mkdir(parents=True)
    (src / "docs" / "spec.md").write_text("# Spec\n" * 1000)
    payload = bytes(range(256)) * 2000
    (src / "data.bin").write_bytes(payload)
    a.agent.clipboard.write(ClipItem.from_paths([str(src)]))

    for _ in range(2):  # second round checks name-collision handling
        await a.gesture("pinch")
        await b.gesture("open_palm")
        await eventually(lambda: a.c.outgoing is None)
        await asyncio.sleep(1.3)  # cooldown-free path, but keep rounds distinct

    recv = tmp_path / "B" / "received"
    assert (recv / "Project" / "data.bin").read_bytes() == payload
    assert (recv / "Project" / "docs" / "spec.md").read_text().startswith("# Spec")
    assert (recv / "Project (1)" / "data.bin").exists()
    assert b.agent.clipboard.written_paths == [str(recv / "Project (1)")]
    assert not list(recv.rglob("*.aircopy-part"))


async def test_sensitive_requires_confirmation(make_agent):
    a, b = await make_agent("A"), await make_agent("B")
    await pair(a, b)
    a.agent.clipboard.write(ClipItem.from_text("password: correct-horse-battery"))
    await a.gesture("pinch")
    assert a.c.status()["pending_confirm"]["kinds"] == ["password"]
    assert b.c.status()["incoming"] is None
    r = await a.api.post("/api/confirm", json={"accept": True})
    assert r.json()["ok"]
    assert b.c.status()["incoming"]["meta"]["summary"] == "(sensitive)"
    await b.gesture("open_palm")
    assert b.agent.clipboard.read().text.startswith("password:")
    hist = b.agent.history.list()[0]
    assert hist["summary"] == "Text (hidden)" and hist["sensitive"]


async def test_three_devices_first_drop_wins(make_agent):
    a, b, c = await make_agent("A"), await make_agent("B"), await make_agent("C")
    await pair(a, b)
    await pair(a, c)
    a.agent.clipboard.write(ClipItem.from_text("only once"))
    res = await a.api.post("/api/grab")
    assert sorted(res.json()["reached"]) == ["B", "C"]
    await c.gesture("open_palm")
    assert c.agent.clipboard.read().text == "only once"
    await eventually(lambda: b.c.status()["incoming"] is None)  # withdrawn from B
    assert b.agent.clipboard.read() is None


async def test_push_to_specific_device(make_agent):
    a, b = await make_agent("A"), await make_agent("B")
    await pair(a, b)
    a.agent.clipboard.write(ClipItem.from_text("pushed"))
    r = await a.api.post(f"/api/send/{b.agent.identity.device_id}")
    assert r.json()["reached"] == ["B"]
    await eventually(lambda: (b.agent.clipboard.read() or ClipItem("text")).text == "pushed")


async def test_unpaired_device_cannot_talk(make_agent):
    a, b = await make_agent("A"), await make_agent("B")
    a.agent.clipboard.write(ClipItem.from_text("private"))
    res = (await a.api.post("/api/grab")).json()
    assert res["reached"] == []
    # B pretends A is trusted with a forged key: handshake must fail on A's side
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

    from aircopy.security.crypto import public_key_bytes

    fake = public_key_bytes(X25519PrivateKey.generate().public_key())
    b.agent.trust.add(a.agent.identity.device_id, "A?", fake, host="127.0.0.1", port=a.agent.cfg.peer_port)
    a.agent.trust.add(b.agent.identity.device_id, "B?", fake, host="127.0.0.1", port=b.agent.cfg.peer_port)
    with pytest.raises(Exception):
        await b.c._request(b.agent.trust.get(a.agent.identity.device_id), {"type": "ping"})


async def test_offer_expires(make_agent):
    a, b = await make_agent("A"), await make_agent("B")
    await pair(a, b)
    a.agent.cfg.transfer.offer_ttl_s = 1.0
    a.agent.clipboard.write(ClipItem.from_text("soon gone"))
    await a.gesture("pinch")
    await eventually(lambda: a.c.outgoing is None and b.c.status()["incoming"] is None, timeout=4)


async def test_relay_fallback(make_agent):
    import uvicorn

    from aircopy.transfer.relay import create_relay_app

    port = free_port()
    server = uvicorn.Server(uvicorn.Config(create_relay_app(), host="127.0.0.1", port=port, log_level="warning"))
    server.install_signal_handlers = lambda: None
    task = asyncio.create_task(server.serve())
    await wait_port(port)
    try:
        url = f"ws://127.0.0.1:{port}"
        a, b = await make_agent("A", relay_url=url), await make_agent("B", relay_url=url)
        await pair(a, b)
        await eventually(lambda: a.agent.relay.connected and b.agent.relay.connected)
        # make direct addresses unreachable on both sides
        for ag, other in ((a, b), (b, a)):
            dev = ag.agent.trust.get(other.agent.identity.device_id)
            dev.host, dev.port = "127.0.0.1", free_port()
        a.agent.clipboard.write(ClipItem.from_text("via relay"))
        res = (await a.api.post("/api/grab")).json()
        assert res["reached"] == ["B"], res
        await b.gesture("open_palm")
        assert b.agent.clipboard.read().text == "via relay"
    finally:
        server.should_exit = True
        await task


async def test_local_api_guards(make_agent):
    a = await make_agent("A")
    import httpx

    base = f"http://127.0.0.1:{a.agent.cfg.local_port}"
    async with httpx.AsyncClient(trust_env=False) as cl:
        assert (await cl.post(f"{base}/api/grab")).status_code == 403  # no custom header
        r = await cl.post(f"{base}/api/grab", headers={"X-AirCopy": "1", "Origin": "https://evil.example"})
        assert r.status_code == 403
        r = await cl.get(f"{base}/api/state", headers={"Host": "evil.example"})
        assert r.status_code == 403  # DNS rebinding
        assert (await cl.get(f"{base}/api/state")).status_code == 200


async def test_peer_port_exposes_no_controls(make_agent):
    a = await make_agent("A")
    import httpx

    async with httpx.AsyncClient(trust_env=False) as cl:
        base = f"http://127.0.0.1:{a.agent.cfg.peer_port}"
        assert (await cl.get(f"{base}/api/state")).status_code == 404
        assert (await cl.post(f"{base}/pair/request", json={})).status_code == 403
        info = (await cl.get(f"{base}/pair/info")).json()
        assert set(info) == {"device_id", "name", "public_key", "fingerprint", "platform", "pairing_open"}
