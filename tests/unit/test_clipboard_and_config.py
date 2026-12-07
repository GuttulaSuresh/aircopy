import json

import pytest

from aircopy.clipboard.item import ClipItem, safe_rel_path
from aircopy.clipboard.memory import MemoryClipboard
from aircopy.config import Config
from aircopy.core.history import History
from aircopy.transfer.channel import ChannelError, pack, unpack


def test_kind_detection():
    assert ClipItem.from_text("https://example.com/a?b=1").kind == "url"
    assert ClipItem.from_text("def f(x):\n    return x\n").kind == "code"
    assert ClipItem.from_text("hello world").kind == "text"
    assert ClipItem.from_text("hi", html="<b>hi</b>").kind == "rich_text"


def test_from_paths_walks_folders(tmp_path):
    d = tmp_path / "Album"
    (d / "sub").mkdir(parents=True)
    (d / "a.txt").write_text("aa")
    (d / "sub" / "b.txt").write_text("bbb")
    single = tmp_path / "c.bin"
    single.write_bytes(b"\0" * 10)
    item = ClipItem.from_paths([str(d), str(single)])
    rels = sorted(f.rel_path for f in item.files)
    assert rels == ["Album/a.txt", "Album/sub/b.txt", "c.bin"]
    assert item.size == 15 and "2 items" in item.summary()


def test_from_paths_limit(tmp_path):
    f = tmp_path / "big"
    f.write_bytes(b"\0" * 2000)
    with pytest.raises(ValueError):
        ClipItem.from_paths([str(f)], max_bytes=1000)


@pytest.mark.parametrize("bad", ["../etc/passwd", "/abs/x", "a/../../b", "C:/Windows/x", ""])
def test_safe_rel_path_rejects(bad):
    with pytest.raises(ValueError):
        safe_rel_path(bad)


def test_safe_rel_path_accepts():
    assert str(safe_rel_path("Album\\sub\\b.txt")) == "Album/sub/b.txt"


def test_memory_clipboard_change_token():
    cb = MemoryClipboard()
    t = cb.change_token()
    cb.write(ClipItem.from_text("x"))
    assert cb.change_token() != t and cb.read().text == "x"


def test_frame_pack_roundtrip():
    h, b = unpack(pack({"type": "chunk", "n": 1}, b"\x00\x01"))
    assert h == {"type": "chunk", "n": 1} and b == b"\x00\x01"
    with pytest.raises(ChannelError):
        unpack(b"\x00\x00\x00\xffabc")


def test_config_roundtrip_and_validation(tmp_path):
    cfg = Config.load(tmp_path)
    cfg.update({"gestures": {"bindings": {"fist": "cancel", "bogus": "copy", "pinch": "explode"}, "stable_frames": "6"}, "transfer": {"auto_paste": 0}, "data_dir": "/evil"})
    cfg.save()
    again = Config.load(tmp_path)
    assert again.gestures.bindings["fist"] == "cancel"
    assert again.gestures.bindings["pinch"] == "copy"  # invalid action ignored
    assert "bogus" not in again.gestures.bindings
    assert again.gestures.stable_frames == 6 and again.transfer.auto_paste is False
    assert again.data_dir == tmp_path
    assert again.device_id == cfg.device_id
    json.loads((tmp_path / "config.json").read_text())


def test_history_privacy(tmp_path):
    cfg = Config.load(tmp_path)
    h = History(cfg.privacy)
    h.add("sent", {"kind": "text", "summary": "hello", "size": 5}, "B")
    h.add("sent", {"kind": "text", "summary": "pw", "size": 2}, "B", sensitive=True)
    items = h.list()
    assert items[0]["summary"] == "Text (hidden)" and items[1]["summary"] == "hello"
    cfg.privacy.history_ttl_s = -1
    assert h.list() == []
    cfg.privacy.keep_history = False
    assert h.add("sent", {"kind": "text"}) is None


def test_demo_mode_never_sends_keystrokes(tmp_path):
    from aircopy.app import Agent

    cfg = Config.load(tmp_path)
    agent = Agent(cfg, clipboard="memory", camera=False, discovery=False, overlay=False)
    assert agent.keys.available is False
    assert agent.keys.copy() is False and agent.keys.paste() is False
    assert "demo mode" in agent.keys.reason
