"""Synthesised copy/paste keystrokes (Ctrl+C/V, or Cmd+C/V on macOS).

Permission notes (also surfaced in the dashboard):
* Windows: works without extra permission, except into apps running elevated
  (as Administrator) when AirCopy is not: UIPI blocks the input.
* macOS: needs Accessibility access for the app that runs AirCopy (Terminal,
  iTerm, Python, or the packaged app). Without it keystrokes are silently dropped.
* Linux: works on X11; on Wayland most compositors block synthetic input, so
  AirCopy only fills the clipboard and you press Ctrl+V yourself.
"""
from __future__ import annotations

import logging
import os
import sys
import time

log = logging.getLogger("aircopy.keys")


class KeySender:
    def __init__(self) -> None:
        self.available = False
        self.reason = ""
        self._kb = None
        if sys.platform.startswith("linux") and os.environ.get("WAYLAND_DISPLAY") and not os.environ.get("DISPLAY"):
            self.reason = "Wayland session: synthetic keystrokes are blocked by the compositor"
            return
        try:
            from pynput.keyboard import Controller, Key

            self._kb = Controller()
            self._mod = Key.cmd if sys.platform == "darwin" else Key.ctrl
            self.available = True
        except Exception as exc:  # no display, missing backend...
            self.reason = "keyboard control unavailable: " + (str(exc).splitlines() or ["unknown error"])[0]

    def _combo(self, char: str) -> bool:
        if not self.available or self._kb is None:
            return False
        try:
            with self._kb.pressed(self._mod):
                self._kb.press(char)
                self._kb.release(char)
            return True
        except Exception as exc:
            log.warning("could not send keystroke: %s", exc)
            return False

    def copy(self) -> bool:
        return self._combo("c")

    def paste(self) -> bool:
        time.sleep(0.05)  # let the clipboard owner settle before the target app reads it
        return self._combo("v")


class NullKeySender:
    available = False

    def __init__(self, reason: str = "Turned off with --no-keys.") -> None:
        self.reason = reason

    def copy(self) -> bool:
        return False

    def paste(self) -> bool:
        return False
