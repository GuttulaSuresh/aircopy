import numpy as np
import pytest

from aircopy.gestures.classifier import classify, palm_size
from aircopy.gestures.types import Gesture
from tests.hands import FIST, OPEN_PALM, PINCH, POINT, make_hand


@pytest.mark.parametrize("scale", [0.4, 1.0, 2.2])
@pytest.mark.parametrize(
    "factory,expected",
    [(OPEN_PALM, Gesture.OPEN_PALM), (FIST, Gesture.FIST), (PINCH, Gesture.PINCH), (POINT, Gesture.NONE)],
)
def test_static_gestures_are_scale_invariant(factory, expected, scale):
    g, conf, _ = classify(factory(scale=scale))
    assert g == expected
    if expected != Gesture.NONE:
        assert conf >= 0.6


def test_translation_invariant():
    g, _, _ = classify(PINCH(offset=(-150, 60)))
    assert g == Gesture.PINCH


def test_pinch_threshold_is_configurable():
    hand = PINCH()
    hand[4, :2] += (18, 18)  # open the pinch a little (ratio ~ 0.3)
    assert classify(hand, pinch_threshold=0.45)[0] == Gesture.PINCH
    assert classify(hand, pinch_threshold=0.15)[0] != Gesture.PINCH


def test_half_open_hand_is_not_a_release():
    # two fingers up, two curled: ambiguous -> NONE (never triggers paste)
    assert classify(make_hand("eecc", "out"))[0] == Gesture.NONE


def test_degenerate_input():
    assert classify(np.zeros((21, 3)))[0] == Gesture.NONE
    with pytest.raises(ValueError):
        classify(np.zeros((5, 3)))


def test_palm_size_positive():
    assert palm_size(OPEN_PALM()) > 50
