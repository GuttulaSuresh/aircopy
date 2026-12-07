import os

import pytest

from aircopy.clipboard.item import ClipItem
from aircopy.config import Config
from aircopy.core.coordinator import sync_key
from aircopy.edge.detector import DragEdgeDetector, panel_geometry
from aircopy.edge.geometry import Bounds, distance_from_edge, edge_hit
from aircopy.edge.strip import parse_drop

SCREEN = Bounds(0, 0, 1920, 1080)


@pytest.mark.parametrize(
    "x,y,edge",
    [(0, 500, "left"), (1919, 500, "right"), (900, 0, "top"), (900, 1079, "bottom"), (960, 540, None), (2, 2, "left"), (1917, 1079, "right")],
)
def test_edge_hit(x, y, edge):
    assert edge_hit(x, y, SCREEN, margin=3) == edge


def test_multi_monitor_inner_seam_is_not_an_edge():
    two = Bounds(-1920, 0, 1920, 1080)  # a second monitor to the left of the main one
    assert edge_hit(0, 500, two, 3) is None
    assert edge_hit(-1920, 500, two, 3) == "left"


def test_distance_from_edge():
    assert distance_from_edge(1900, 10, SCREEN, "right") == 19
    assert distance_from_edge(5, 10, SCREEN, "left") == 5


def det(active={"right"}):
    return DragEdgeDetector(SCREEN, lambda: set(active), margin=3, drag_threshold=12)


def test_plain_cursor_movement_never_triggers():
    d = det()
    assert d.move(1919, 500) == []


def test_click_at_the_edge_is_not_a_drag():
    d = det()
    d.press(1919, 500)
    assert d.move(1915, 500) == []  # moved 4 px: still a click
    assert d.release(1915, 500) == []


def test_drag_to_configured_edge_shows_then_release_hides():
    d = det()
    d.press(1000, 500)
    assert d.move(1500, 500) == []
    ev = d.move(1919, 520)
    assert [(e.kind, e.edge) for e in ev] == [("show", "right")]
    assert d.move(1800, 520) == []  # moving onto the panel keeps it
    assert [(e.kind, e.edge) for e in d.release(1800, 520)] == [("released", "right")]


def test_drag_to_unconfigured_edge_does_nothing():
    d = det(active={"right"})
    d.press(1000, 500)
    d.move(500, 500)
    assert d.move(0, 500) == []


def test_moving_away_hides_and_returning_shows_again():
    d = det()
    d.press(1000, 500)
    d.move(1919, 500)
    assert [e.kind for e in d.move(1300, 500)] == ["hide"]
    assert [e.kind for e in d.move(1919, 500)] == ["show"]


def test_panel_geometry_stays_on_screen():
    l, t, w, h = panel_geometry("right", 1919, 5, SCREEN)
    assert l + w == 1920 and t == 0 and h == 280
    l, t, w, h = panel_geometry("bottom", 1910, 1079, SCREEN)
    assert t + h == 1080 and l + w == 1920
    l, t, w, h = panel_geometry("left", 0, 540, Bounds(-1920, 0, 0, 1080))
    assert l == -1920


def test_parse_drop(tmp_path):
    a = tmp_path / "a b.txt"
    a.write_text("x")
    b = tmp_path / "c"
    b.mkdir()
    split = lambda s: s.split("|")  # stand-in for Tcl's list splitting
    assert parse_drop(split, f"{a}|{b}") == ("files", [str(a), str(b)])
    assert parse_drop(split, "just some text") == ("text", "just some text")
    assert parse_drop(lambda s: (_ for _ in ()).throw(ValueError()), "{unbalanced") == ("text", "{unbalanced")


def test_layout_settings_validation(tmp_path):
    cfg = Config.load(tmp_path)
    assert cfg.privacy.camera_enabled is False  # camera off by default
    cfg.update({"edge": {"layout": {"right": "dev1", "diagonal": "x"}, "clipboard_sync": True}})
    cfg.save()
    again = Config.load(tmp_path)
    assert again.edge.layout == {"left": "", "right": "dev1", "top": "", "bottom": ""}
    assert again.edge.clipboard_sync is True


def test_sync_key_ignores_line_ending_rewrites():
    assert sync_key(ClipItem.from_text("a\r\nb\r\n")) == sync_key(ClipItem.from_text("a\nb"))
    assert sync_key(ClipItem.from_text("a", html="<b>a</b>")) == sync_key(ClipItem.from_text("a"))
    assert sync_key(ClipItem.from_text("a")) != sync_key(ClipItem.from_text("b"))
