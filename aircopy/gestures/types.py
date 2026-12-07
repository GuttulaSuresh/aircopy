from __future__ import annotations

import enum
import time
from dataclasses import dataclass, field

import numpy as np


class Gesture(str, enum.Enum):
    NONE = "none"
    PINCH = "pinch"
    FIST = "fist"
    OPEN_PALM = "open_palm"
    SWIPE_LEFT = "swipe_left"
    SWIPE_RIGHT = "swipe_right"

    @property
    def is_closed(self) -> bool:
        return self in (Gesture.PINCH, Gesture.FIST)


@dataclass
class HandObservation:
    """One camera frame's worth of hand analysis."""

    hand_present: bool
    gesture: Gesture = Gesture.NONE
    confidence: float = 0.0
    landmarks: np.ndarray | None = None  # (21, 3) in pixel units (x, y, z*width)
    palm_center: tuple[float, float] | None = None  # pixels
    palm_size: float = 0.0  # wrist -> middle-finger MCP, pixels
    metrics: dict[str, float] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.monotonic)


@dataclass
class GestureEvent:
    gesture: Gesture
    confidence: float
    timestamp: float = field(default_factory=time.monotonic)
    after_closed: bool = False  # an OPEN_PALM that follows a pinch/fist = "release"
    source: str = "camera"  # "camera" | "simulated"

    def to_dict(self) -> dict:
        return {
            "gesture": self.gesture.value,
            "confidence": round(self.confidence, 3),
            "after_closed": self.after_closed,
            "source": self.source,
        }
