"""Turns a noisy per-frame classification stream into clean gesture *events*.

Guards against accidental and duplicate triggers:

* confidence gate      frames below ``min_confidence`` count as NONE
* stability            a gesture must win ``stable_frames`` consecutive frames
* edge-triggering      an event fires only when the held gesture *changes*
                       (holding a pinch for 5 s = one event, not 150)
* cooldown             the same gesture can't fire twice within ``cooldown_s``
* release arming       OPEN_PALM events carry ``after_closed`` = a pinch/fist
                       was held within ``closed_memory_s``; the coordinator only
                       pastes on armed releases, so waving at the camera is harmless
* hand-loss reset      losing the hand for a moment resets the held gesture
"""
from __future__ import annotations

import time
from collections import deque

from ..config import GestureSettings
from .types import Gesture, GestureEvent, HandObservation

HAND_LOST_RESET_S = 0.6
SWIPE_WINDOW_S = 0.35


class GestureStateMachine:
    def __init__(self, settings: GestureSettings, mirror: bool = True, clock=time.monotonic):
        self.s = settings
        self.mirror = mirror
        self.clock = clock
        self.held: Gesture = Gesture.NONE
        self._candidate: Gesture = Gesture.NONE
        self._run = 0
        self._last_fire: dict[Gesture, float] = {}
        self._last_closed_at = -1e9
        self._last_hand_at = -1e9
        self._track: deque[tuple[float, float, float]] = deque()  # (t, x, palm)

    def reset(self) -> None:
        self.held = Gesture.NONE
        self._candidate = Gesture.NONE
        self._run = 0
        self._track.clear()

    def _cooled(self, g: Gesture, now: float) -> bool:
        return now - self._last_fire.get(g, -1e9) >= self.s.cooldown_s

    def _fire(self, g: Gesture, conf: float, now: float) -> GestureEvent:
        self._last_fire[g] = now
        ev = GestureEvent(g, conf, timestamp=now)
        if g == Gesture.OPEN_PALM:
            ev.after_closed = (now - self._last_closed_at) <= self.s.closed_memory_s
        return ev

    def update(self, obs: HandObservation) -> list[GestureEvent]:
        now = obs.timestamp if obs.timestamp else self.clock()
        events: list[GestureEvent] = []

        if not obs.hand_present:
            if now - self._last_hand_at > HAND_LOST_RESET_S:
                self.reset()
            return events
        self._last_hand_at = now

        # ---- dynamic gesture: horizontal swipe -----------------------------
        if obs.palm_center and obs.palm_size > 0:
            self._track.append((now, obs.palm_center[0], obs.palm_size))
            while self._track and now - self._track[0][0] > SWIPE_WINDOW_S:
                self._track.popleft()
            if len(self._track) >= 4:
                t0, x0, p0 = self._track[0]
                dt = now - t0
                if dt > 0.1:
                    speed = (obs.palm_center[0] - x0) / (((p0 + obs.palm_size) / 2) * dt)
                    if self.mirror:
                        speed = -speed  # camera image is un-mirrored; report from the user's view
                    if abs(speed) >= self.s.swipe_min_speed and self.held not in (Gesture.PINCH, Gesture.FIST):
                        g = Gesture.SWIPE_RIGHT if speed > 0 else Gesture.SWIPE_LEFT
                        if self._cooled(g, now):
                            events.append(self._fire(g, min(1.0, abs(speed) / (2 * self.s.swipe_min_speed)), now))
                        self._track.clear()
                        self.reset_candidate()
                        return events

        # ---- static gestures ---------------------------------------------
        g = obs.gesture if obs.confidence >= self.s.min_confidence else Gesture.NONE
        if g == self._candidate:
            self._run += 1
        else:
            self._candidate, self._run = g, 1

        if self._run >= self.s.stable_frames and g != self.held:
            self.held = g
            if g.is_closed:
                self._last_closed_at = now
            if g != Gesture.NONE and self._cooled(g, now):
                events.append(self._fire(g, obs.confidence, now))
        elif self.held.is_closed and g == self.held:
            self._last_closed_at = now  # keep arming while the pinch is held

        return events

    def reset_candidate(self) -> None:
        self._candidate, self._run = Gesture.NONE, 0
