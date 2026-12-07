"""Floating, always-on-top status pill ("Holding: …", "Delivered to …").

Runs Tk in a separate process so it can own its own main thread (required on
macOS) and can never stall the agent. If Tk is unavailable the overlay is a
no-op; the dashboard still shows the same state.
"""
from __future__ import annotations

import logging
import multiprocessing as mp
import queue

log = logging.getLogger("aircopy.overlay")

TONES = {"info": "#334155", "hold": "#0EA5E9", "carry": "#8B5CF6", "ok": "#16A34A", "warn": "#D97706"}


def _overlay_proc(q: "mp.Queue") -> None:  # pragma: no cover - needs a display
    import tkinter as tk

    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    try:
        root.attributes("-alpha", 0.93)
    except tk.TclError:
        pass
    label = tk.Label(root, text="", fg="white", bg=TONES["info"], font=("Segoe UI", 12, "bold"), padx=18, pady=10)
    label.pack()
    root.withdraw()
    hide_job = [None]

    def place():
        root.update_idletasks()
        w, sw = root.winfo_width(), root.winfo_screenwidth()
        root.geometry(f"+{(sw - w) // 2}+36")

    def poll():
        try:
            while True:
                msg = q.get_nowait()
                if msg is None:
                    root.destroy()
                    return
                text, tone = msg
                if hide_job[0]:
                    root.after_cancel(hide_job[0])
                    hide_job[0] = None
                if text:
                    label.config(text=("✊ " if tone == "hold" else "✋ " if tone == "carry" else "") + text, bg=TONES.get(tone, TONES["info"]))
                    root.deiconify()
                    place()
                    if tone in ("ok", "info", "warn"):
                        hide_job[0] = root.after(2500, root.withdraw)
                else:
                    root.withdraw()
        except queue.Empty:
            pass
        root.after(50, poll)

    root.after(50, poll)
    root.mainloop()


class Overlay:
    def __init__(self) -> None:
        self._q: mp.Queue | None = None
        self._p: mp.Process | None = None

    def start(self) -> bool:
        try:
            import tkinter  # noqa: F401
        except Exception:
            log.info("tkinter not available; overlay disabled")
            return False
        ctx = mp.get_context("spawn")
        self._q = ctx.Queue()
        self._p = ctx.Process(target=_overlay_proc, args=(self._q,), daemon=True, name="aircopy-overlay")
        self._p.start()
        return True

    def show(self, text: str | None, tone: str = "info") -> None:
        if self._q and self._p and self._p.is_alive():
            self._q.put((text, tone))

    def hide(self) -> None:
        self.show(None)

    def stop(self) -> None:
        if self._q:
            try:
                self._q.put(None)
            except Exception:
                pass
        if self._p:
            self._p.join(timeout=1)
            if self._p.is_alive():
                self._p.terminate()
