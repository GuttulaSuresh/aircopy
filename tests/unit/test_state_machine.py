from aircopy.config import GestureSettings
from aircopy.gestures.classifier import classify, palm_center, palm_size
from aircopy.gestures.state_machine import GestureStateMachine
from aircopy.gestures.types import Gesture, HandObservation
from tests.hands import FIST, OPEN_PALM, PINCH, POINT

DT = 1 / 30


class Feed:
    def __init__(self, **settings):
        self.s = GestureSettings(**settings)
        self.sm = GestureStateMachine(self.s, mirror=True)
        self.t = 100.0
        self.events = []

    def frames(self, factory, n, conf=None, dx=0.0, **kw):
        for i in range(n):
            self.t += DT
            lm = factory(offset=(dx * i, 0), **kw) if factory else None
            if lm is None:
                obs = HandObservation(hand_present=False, timestamp=self.t)
            else:
                g, c, _ = classify(lm)
                obs = HandObservation(True, g, c if conf is None else conf, lm, palm_center(lm), palm_size(lm), timestamp=self.t)
            self.events += self.sm.update(obs)
        return self

    def names(self):
        return [e.gesture for e in self.events]


def test_held_pinch_fires_once():
    f = Feed().frames(PINCH, 120)
    assert f.names() == [Gesture.PINCH]


def test_needs_stable_frames():
    f = Feed(stable_frames=4)
    f.frames(PINCH, 3).frames(POINT, 3).frames(PINCH, 3)
    assert f.names() == []


def test_low_confidence_ignored():
    f = Feed(min_confidence=0.8).frames(PINCH, 20, conf=0.5)
    assert f.names() == []


def test_release_is_armed_after_pinch():
    f = Feed().frames(PINCH, 10).frames(OPEN_PALM, 10)
    assert f.names() == [Gesture.PINCH, Gesture.OPEN_PALM]
    assert f.events[-1].after_closed is True


def test_bare_open_hand_is_not_armed():
    f = Feed().frames(OPEN_PALM, 10)
    assert f.names() == [Gesture.OPEN_PALM]
    assert f.events[0].after_closed is False


def test_arming_expires():
    f = Feed(closed_memory_s=0.5).frames(FIST, 10).frames(POINT, 30).frames(OPEN_PALM, 10)
    assert f.events[-1].gesture == Gesture.OPEN_PALM
    assert f.events[-1].after_closed is False


def test_cooldown_blocks_rapid_repeat():
    f = Feed(cooldown_s=2.0).frames(PINCH, 6).frames(POINT, 6).frames(PINCH, 6)
    assert f.names() == [Gesture.PINCH]
    f.frames(POINT, 60).frames(PINCH, 6)  # > 2 s later
    assert f.names() == [Gesture.PINCH, Gesture.PINCH]


def test_hand_loss_resets_held_gesture():
    f = Feed(cooldown_s=0.0).frames(PINCH, 6).frames(None, 30).frames(PINCH, 6)
    assert f.names() == [Gesture.PINCH, Gesture.PINCH]


def test_swipe_direction_mirrored_to_user_view():
    # palm moves toward smaller image-x quickly = user's right in a mirrored view
    f = Feed().frames(OPEN_PALM, 12, dx=-25)
    assert Gesture.SWIPE_RIGHT in f.names()
    g = Feed().frames(OPEN_PALM, 12, dx=25)
    assert Gesture.SWIPE_LEFT in g.names()


def test_no_swipe_while_carrying():
    f = Feed().frames(PINCH, 6).frames(PINCH, 12, dx=-25)
    assert Gesture.SWIPE_RIGHT not in f.names() and Gesture.SWIPE_LEFT not in f.names()
