"""Synthetic MediaPipe-style hand landmarks (pixel units) for testing the classifier."""
from __future__ import annotations

import numpy as np

WRIST = np.array([320.0, 400.0, 0.0])
MCPS = {"index": (290, 300), "middle": (315, 300), "ring": (340, 305), "pinky": (362, 315)}
BASE_IDX = {"index": 5, "middle": 9, "ring": 13, "pinky": 17}


def _finger(mcp, state):
    x, y = mcp
    if state == "extended":
        return [(x, y), (x, y - 35), (x, y - 60), (x, y - 82)]
    # curled: tip folds back toward the palm
    return [(x, y), (x, y - 25), (x + 2, y - 5), (x + 3, y + 22)]


def make_hand(fingers="eeee", thumb="out", pinch=False, offset=(0.0, 0.0), scale=1.0) -> np.ndarray:
    """fingers: 4 chars for index..pinky, 'e' extended / 'c' curled.
    thumb: 'out' (spread away) or 'in' (tucked across the palm)."""
    pts = np.zeros((21, 3))
    pts[0] = WRIST
    pts[1] = (300, 380, 0)
    pts[2] = (272, 352, 0)
    pts[3] = (252, 325, 0)
    pts[4] = (232, 298, 0) if thumb == "out" else (300, 318, 0)
    for i, name in enumerate(["index", "middle", "ring", "pinky"]):
        state = "extended" if fingers[i] == "e" else "curled"
        for j, (x, y) in enumerate(_finger(MCPS[name], state)):
            pts[BASE_IDX[name] + j] = (x, y, 0)
    if pinch:
        # index bends down to meet the thumb tip
        pts[4] = (268, 262, 0)
        pts[6] = (288, 268, 0)
        pts[7] = (280, 258, 0)
        pts[8] = (272, 256, 0)
    pts[:, :2] = (pts[:, :2] - WRIST[:2]) * scale + WRIST[:2] + np.array(offset)
    return pts


OPEN_PALM = lambda **kw: make_hand("eeee", "out", **kw)  # noqa: E731
FIST = lambda **kw: make_hand("cccc", "in", **kw)  # noqa: E731
PINCH = lambda **kw: make_hand("eeee", "out", pinch=True, **kw)  # noqa: E731
POINT = lambda **kw: make_hand("eccc", "in", **kw)  # noqa: E731
