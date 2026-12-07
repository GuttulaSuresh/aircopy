"""What the OS lets us do for edge detection and shortcuts.

* Windows: global mouse/keyboard hooks need no permission.
* macOS: watching the cursor and keys needs Input Monitoring, and the hook
  itself needs Accessibility. Without them pynput's listener gets no events.
* Linux Wayland: global hooks are not allowed; X11 works.
"""
from __future__ import annotations

import ctypes
import os
import sys


def check() -> dict:
    if sys.platform == "win32":
        return {"ok": True, "notes": []}
    if sys.platform == "darwin":
        notes = []
        ok = True
        try:
            ax = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
            ax.AXIsProcessTrusted.restype = ctypes.c_bool
            if not ax.AXIsProcessTrusted():
                ok = False
                notes.append("Allow Accessibility for the app running AirCopy (System Settings > Privacy & Security > Accessibility).")
        except OSError:
            pass
        try:
            iokit = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/IOKit.framework/IOKit")
            iokit.IOHIDCheckAccess.restype = ctypes.c_int
            if iokit.IOHIDCheckAccess(1) != 0:  # kIOHIDRequestTypeListenEvent; 0 = granted
                ok = False
                notes.append("Allow Input Monitoring for the app running AirCopy (System Settings > Privacy & Security > Input Monitoring).")
        except (OSError, AttributeError):
            pass
        if notes:
            notes.append("Then restart AirCopy: macOS applies these only to newly started apps.")
        return {"ok": ok, "notes": notes}
    if os.environ.get("WAYLAND_DISPLAY") and not os.environ.get("DISPLAY"):
        return {"ok": False, "notes": ["Wayland blocks global mouse hooks. Use the Send buttons in the dashboard instead."]}
    return {"ok": True, "notes": []}
