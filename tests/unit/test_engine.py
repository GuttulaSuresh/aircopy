"""GestureEngine glue without a webcam: feed it MediaPipe-shaped results."""
from types import SimpleNamespace

import cv2
import numpy as np

from aircopy.config import GestureSettings
from aircopy.gestures.engine import GestureEngine
from aircopy.gestures.types import Gesture
from tests.hands import OPEN_PALM, PINCH

W, H = 640, 480


def fake_result(hand_px):
    """Convert pixel landmarks into MediaPipe's normalised NormalizedLandmark list."""
    if hand_px is None:
        return SimpleNamespace(hand_landmarks=[])
    lms = [SimpleNamespace(x=p[0] / W, y=p[1] / H, z=0.0) for p in hand_px]
    return SimpleNamespace(hand_landmarks=[lms])


def test_engine_observation_and_events():
    events = []
    eng = GestureEngine(GestureSettings(), None, on_event=events.append)
    t = 0.0
    for factory, n in ((PINCH, 8), (OPEN_PALM, 8)):
        for _ in range(n):
            t += 1 / 30
            obs = eng._observe(fake_result(factory()), W, H)
            obs.timestamp = t
            events += eng.sm.update(obs)
    assert [e.gesture for e in events] == [Gesture.PINCH, Gesture.OPEN_PALM]
    assert events[-1].after_closed


def test_engine_no_hand_and_preview_render():
    eng = GestureEngine(GestureSettings(), None, on_event=lambda e: None)
    assert eng._observe(fake_result(None), W, H).hand_present is False
    frame = np.zeros((H, W, 3), dtype=np.uint8)
    obs = eng._observe(fake_result(PINCH()), W, H)
    eng.overlay_text = "Holding: hello"
    jpg = eng._render_preview(frame, obs)
    img = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
    assert img.shape == (H, W, 3) and img.sum() > 0  # skeleton + labels were drawn


def test_engine_reports_missing_model():
    statuses = []
    eng = GestureEngine(GestureSettings(), None, on_event=lambda e: None, on_status=statuses.append)
    eng.start()
    eng._thread.join(5)
    assert statuses and "aircopy setup" in (statuses[-1]["error"] or "")


def test_qr_scan_reads_pairing_code():
    import qrcode

    eng = GestureEngine(GestureSettings(), None, on_event=lambda e: None)
    img = qrcode.make("aircopy://pair?id=x&h=1.2.3.4&p=1&k=AA&c=ABCD-EFGH", box_size=6).convert("RGB")
    canvas = np.full((H, W, 3), 255, np.uint8)
    arr = np.array(img)[:, :, ::-1]
    canvas[20 : 20 + arr.shape[0], 20 : 20 + arr.shape[1]] = arr
    eng._latest_bgr = canvas
    assert eng.scan_qr(timeout_s=2).startswith("aircopy://pair?")
