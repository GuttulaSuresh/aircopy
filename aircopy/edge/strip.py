"""The drop panel: a small always-on-top window that appears at a screen edge
during a drag and accepts files, folders, text and images as a native drop
target (OLE IDropTarget on Windows, NSDraggingDestination on macOS, XDND on
Linux) through tkdnd / tkinterdnd2.

It runs in its own process (Tk must own a main thread, notably on macOS).
Commands arrive on ``cmd_q``; results go back on ``evt_q``:

    cmd: ("show", edge, left, top, width, height, device_name) | ("hide",) | ("quit",)
    evt: ("ready",) | ("error", message) | ("drop", edge, "files", [paths]) | ("drop", edge, "text", text)
"""
from __future__ import annotations

import logging
import multiprocessing as mp
import os
import queue

log = logging.getLogger("aircopy.edge")

ARROWS = {"left": "←", "right": "→", "top": "↑", "bottom": "↓"}


def parse_drop(tk_splitlist, data: str) -> tuple[str, object]:
    """tkdnd hands over either a Tcl list of paths or plain text."""
    try:
        parts = list(tk_splitlist(data))
    except Exception:
        parts = []
    if parts and all(os.path.exists(p) for p in parts):
        return "files", parts
    return "text", data


def _strip_proc(cmd_q: "mp.Queue", evt_q: "mp.Queue") -> None:  # pragma: no cover - needs a display
    from .geometry import make_dpi_aware

    make_dpi_aware()
    try:
        import tkinter as tk

        from tkinterdnd2 import COPY, DND_FILES, DND_TEXT, TkinterDnD
    except Exception as exc:
        evt_q.put(("error", f"drop panel unavailable: {exc}"))
        return
    try:
        root = TkinterDnD.Tk()
    except Exception as exc:
        evt_q.put(("error", f"drop panel unavailable: {exc}"))
        return
    root.withdraw()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    try:
        root.attributes("-alpha", 0.95)
    except tk.TclError:
        pass
    IDLE, HOT, DONE = "#2F6FB0", "#1F5A96", "#2F8A5E"
    frame = tk.Frame(root, bg=IDLE)
    frame.pack(fill="both", expand=True)
    label = tk.Label(frame, text="", fg="white", bg=IDLE, font=("Segoe UI", 13, "bold"), justify="center", wraplength=170)
    label.pack(fill="both", expand=True, padx=12, pady=12)
    state = {"edge": "", "device": "", "dropped": False, "hide_job": None}

    def paint(bg: str, text: str) -> None:
        frame.config(bg=bg)
        label.config(bg=bg, text=text)

    def hide() -> None:
        state["dropped"] = False
        root.withdraw()

    def on_enter(e):
        paint(HOT, f"Release to send to\n{state['device']}")
        return COPY

    def on_leave(e):
        if not state["dropped"]:
            paint(IDLE, f"{ARROWS.get(state['edge'], '')}  Drop here to send to\n{state['device']}")
        return COPY

    def on_drop(e):
        kind, data = parse_drop(root.tk.splitlist, e.data)
        state["dropped"] = True
        paint(DONE, f"Sending to\n{state['device']}…")
        evt_q.put(("drop", state["edge"], kind, data))
        if state["hide_job"]:
            root.after_cancel(state["hide_job"])
        state["hide_job"] = root.after(1400, hide)
        return COPY

    for w in (frame, label):
        w.drop_target_register(DND_FILES, DND_TEXT)
        w.dnd_bind("<<DropEnter>>", on_enter)
        w.dnd_bind("<<DropPosition>>", lambda e: COPY)
        w.dnd_bind("<<DropLeave>>", on_leave)
        w.dnd_bind("<<Drop>>", on_drop)

    def poll() -> None:
        try:
            while True:
                msg = cmd_q.get_nowait()
                if msg[0] == "quit":
                    root.destroy()
                    return
                if msg[0] == "show":
                    _, edge, left, top_, w, h, device = msg
                    state.update(edge=edge, device=device, dropped=False)
                    if state["hide_job"]:
                        root.after_cancel(state["hide_job"])
                        state["hide_job"] = None
                    label.config(wraplength=max(80, w - 24))
                    paint(IDLE, f"{ARROWS.get(edge, '')}  Drop here to send to\n{device}")
                    root.geometry(f"{w}x{h}+{left}+{top_}")
                    root.deiconify()
                    root.lift()
                    root.attributes("-topmost", True)
                elif msg[0] == "hide" and not state["dropped"]:
                    # the drop event can arrive just after the mouse-up; wait briefly before hiding
                    if state["hide_job"]:
                        root.after_cancel(state["hide_job"])
                    state["hide_job"] = root.after(600, lambda: None if state["dropped"] else hide())
        except queue.Empty:
            pass
        root.after(15, poll)

    evt_q.put(("ready",))
    root.after(15, poll)
    root.mainloop()


class DropStrip:
    def __init__(self) -> None:
        ctx = mp.get_context("spawn")
        self.cmd_q: mp.Queue = ctx.Queue()
        self.evt_q: mp.Queue = ctx.Queue()
        self._p = ctx.Process(target=_strip_proc, args=(self.cmd_q, self.evt_q), daemon=True, name="aircopy-dropstrip")

    def start(self) -> None:
        self._p.start()

    @property
    def alive(self) -> bool:
        return self._p.is_alive()

    def show(self, edge: str, geom: tuple[int, int, int, int], device: str) -> None:
        self.cmd_q.put(("show", edge, *geom, device))

    def hide(self) -> None:
        self.cmd_q.put(("hide",))

    def stop(self) -> None:
        try:
            self.cmd_q.put(("quit",))
        except Exception:
            pass
        self._p.join(timeout=1.5)
        if self._p.is_alive():
            self._p.terminate()
