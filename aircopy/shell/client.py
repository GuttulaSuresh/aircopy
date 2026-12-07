"""Agent-side handle on the shell process (tray + glow overlays + drop card).

Same surface as ``edge.strip.DropStrip`` (start/stop/show/hide/evt_q/alive), so
EdgeService can use either; plus ``fx`` for animations and ``tray`` for menu state.
"""
from __future__ import annotations

import importlib.util
import multiprocessing as mp


def qt_available() -> bool:
    return importlib.util.find_spec("PySide6") is not None


def _shell_main(cmd_q, evt_q, opts) -> None:  # pragma: no cover - child process
    from .app import run_shell

    run_shell(cmd_q, evt_q, opts)


class ShellClient:
    def __init__(self, opts: dict | None = None) -> None:
        ctx = mp.get_context("spawn")
        self.cmd_q: mp.Queue = ctx.Queue()
        self.evt_q: mp.Queue = ctx.Queue()
        self._p = ctx.Process(target=_shell_main, args=(self.cmd_q, self.evt_q, dict(opts or {})), daemon=True, name="aircopy-shell")

    def start(self) -> None:
        self._p.start()

    @property
    def alive(self) -> bool:
        return self._p.is_alive()

    def _put(self, cmd: str, args: dict) -> None:
        try:
            self.cmd_q.put_nowait((cmd, args))
        except Exception:
            pass

    # DropStrip-compatible
    def show(self, edge: str, geom, device: str) -> None:
        self._put("drop_show", {"edge": edge, "device": device})

    def hide(self) -> None:
        self._put("drop_hide", {})

    # animations / tray
    def fx(self, cmd: str, args: dict | None = None) -> None:
        self._put(cmd, dict(args or {}))

    def tray(self, **state) -> None:
        self._put("tray", state)

    def stop(self) -> None:
        self._put("quit", {})
        self._p.join(timeout=2.0)
        if self._p.is_alive():
            self._p.terminate()
