"""Static hand-pose classification from MediaPipe's 21 hand landmarks.

Landmark indices (MediaPipe Hands):
    0 wrist | thumb 1-4 | index 5-8 | middle 9-12 | ring 13-16 | pinky 17-20
    (MCP, PIP, DIP, TIP for each finger; CMC, MCP, IP, TIP for the thumb)

All measurements are normalised by the palm size (wrist -> middle MCP), which
makes the rules independent of how far the hand is from the camera.
"""
from __future__ import annotations

import numpy as np

from .types import Gesture

WRIST = 0
THUMB_TIP, THUMB_IP, THUMB_MCP = 4, 3, 2
FINGERS = {  # name: (mcp, pip, tip)
    "index": (5, 6, 8),
    "middle": (9, 10, 12),
    "ring": (13, 14, 16),
    "pinky": (17, 18, 20),
}
INDEX_TIP, INDEX_MCP, MIDDLE_MCP = 8, 5, 9

HAND_CONNECTIONS = [
    (0, 1), (1, 2), (2, 3), (3, 4),
    (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12),
    (9, 13), (13, 14), (14, 15), (15, 16),
    (13, 17), (0, 17), (17, 18), (18, 19), (19, 20),
]

EXTENDED_MIN = 0.12  # (|wrist->tip| - |wrist->pip|) / palm above this = extended
CURLED_MAX = 0.02  # below this = curled


def _d(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.linalg.norm(a[:2] - b[:2]))  # 2-D: MediaPipe's z is noisy


def palm_size(lm: np.ndarray) -> float:
    return _d(lm[WRIST], lm[MIDDLE_MCP])


def palm_center(lm: np.ndarray) -> tuple[float, float]:
    pts = lm[[0, 5, 9, 13, 17], :2]
    c = pts.mean(axis=0)
    return float(c[0]), float(c[1])


def finger_extension(lm: np.ndarray) -> dict[str, float]:
    p = palm_size(lm) or 1.0
    return {
        name: (_d(lm[WRIST], lm[tip]) - _d(lm[WRIST], lm[pip])) / p
        for name, (_mcp, pip, tip) in FINGERS.items()
    }


def classify(lm: np.ndarray, pinch_threshold: float = 0.33) -> tuple[Gesture, float, dict[str, float]]:
    """Classify a single frame. Returns (gesture, confidence 0..1, metrics)."""
    lm = np.asarray(lm, dtype=float)
    if lm.shape[0] != 21:
        raise ValueError("expected 21 landmarks")
    p = palm_size(lm)
    if p <= 1e-6:
        return Gesture.NONE, 0.0, {}

    ext = finger_extension(lm)
    pinch_ratio = _d(lm[THUMB_TIP], lm[INDEX_TIP]) / p
    thumb_spread = _d(lm[THUMB_TIP], lm[INDEX_MCP]) / p
    n_ext = sum(e > EXTENDED_MIN for e in ext.values())
    n_curl = sum(e < CURLED_MAX for e in ext.values())
    metrics = {"pinch_ratio": pinch_ratio, "thumb_spread": thumb_spread, "extended": n_ext, "curled": n_curl, **{f"ext_{k}": v for k, v in ext.items()}}

    # FIST: all four fingers curled into the palm.
    if n_curl == 4:
        depth = -np.mean(list(ext.values()))  # deeper curl -> more negative extension
        conf = float(np.clip(0.6 + depth * 1.5, 0.0, 1.0))
        return Gesture.FIST, conf, metrics

    # PINCH: thumb tip touching index tip (other fingers free).
    if pinch_ratio < pinch_threshold:
        conf = float(np.clip(0.55 + (pinch_threshold - pinch_ratio) / pinch_threshold, 0.0, 1.0))
        return Gesture.PINCH, conf, metrics

    # OPEN PALM: all four fingers extended and the thumb away from the index.
    if n_ext == 4 and thumb_spread > 0.45:
        mean_ext = float(np.mean(list(ext.values())))
        conf = float(np.clip(0.5 + mean_ext * 1.2, 0.0, 1.0))
        return Gesture.OPEN_PALM, conf, metrics

    return Gesture.NONE, 0.0, metrics
