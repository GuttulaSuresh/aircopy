"""Command line entry point: ``aircopy [run|setup|doctor|relay]``."""
from __future__ import annotations

import argparse
import asyncio
import logging
import platform
import sys
import threading
from pathlib import Path

from . import __version__
from .config import Config


def _common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--data-dir", type=Path, help="settings/keys directory (default ~/.aircopy or $AIRCOPY_HOME)")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="aircopy", description="AirCopy: gesture-based cross-device copy & paste")
    ap.add_argument("--version", action="version", version=f"aircopy {__version__}")
    sub = ap.add_subparsers(dest="cmd")

    run = sub.add_parser("run", help="start the agent (default)")
    _common(run)
    run.add_argument("--name", help="device name shown to other devices")
    run.add_argument("--peer-port", type=int, help="LAN port for pairing/transfers (default 47800)")
    run.add_argument("--local-port", type=int, help="localhost dashboard port (default 47801)")
    run.add_argument("--bind", default="0.0.0.0", help="address for the LAN server")
    run.add_argument("--no-camera", action="store_true", help="disable gesture recognition (dashboard buttons still work)")
    run.add_argument("--clipboard", default="auto", choices=["auto", "memory"], help="memory = simulated clipboard for demos/tests")
    run.add_argument("--no-keys", action="store_true", help="never synthesise Ctrl/Cmd+C or V")
    run.add_argument("--no-discovery", action="store_true", help="disable mDNS discovery/advertising")
    run.add_argument("--no-overlay", action="store_true", help="disable the floating status pill")
    run.add_argument("--no-tray", action="store_true", help="no tray icon or screen-edge animations")
    run.add_argument("--no-edge", action="store_true", help="disable screen-edge transfers and shortcuts")
    run.add_argument("--relay", default="", help="relay URL for devices on different networks, e.g. wss://relay.example.com")
    run.add_argument("--dev", action="store_true", help="enable debug endpoints (simulated gestures/clipboard)")
    run.add_argument("--open", action="store_true", help="open the dashboard in the browser")
    run.add_argument("--window", action="store_true", help="open the dashboard in a native window (needs pywebview)")
    run.add_argument("-v", "--verbose", action="store_true")

    setup = sub.add_parser("setup", help="download the hand model and check camera/permissions")
    _common(setup)

    doc = sub.add_parser("doctor", help="print a diagnostics report")
    _common(doc)

    relay = sub.add_parser("relay", help="run a relay server for devices on different networks")
    relay.add_argument("--host", default="0.0.0.0")
    relay.add_argument("--port", type=int, default=47900)
    return ap


def cmd_run(args) -> int:
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    cfg = Config.load(args.data_dir)
    if args.name:
        cfg.device_name = args.name
    if args.peer_port:
        cfg.peer_port = args.peer_port
    if args.local_port:
        cfg.local_port = args.local_port
    cfg.save()

    from .app import Agent

    camera = not args.no_camera
    if camera:
        from .gestures.model import find_model

        if not find_model(cfg.data_dir):
            try:
                from .gestures.model import ensure_model

                ensure_model(cfg.data_dir)
            except Exception as exc:
                print(f"! Hand model unavailable ({exc}). Run `aircopy setup`; continuing without the camera.")
                camera = False

    agent = Agent(
        cfg,
        clipboard=args.clipboard,
        camera=camera,
        keys=not args.no_keys,
        discovery=not args.no_discovery,
        overlay=not args.no_overlay,
        dev=args.dev,
        relay_url=args.relay,
        bind_host=args.bind,
        edge=not args.no_edge and args.clipboard != "memory",
        shell=not args.no_tray,
    )

    if args.window:
        try:
            import webview  # type: ignore[import-not-found]
        except ImportError:
            print("pywebview is not installed: pip install 'aircopy[window]'. Falling back to the browser.")
            args.window, args.open = False, True
    if args.window:
        t = threading.Thread(target=lambda: asyncio.run(agent.run()), daemon=True)
        t.start()
        webview.create_window("AirCopy", f"http://127.0.0.1:{cfg.local_port}/", width=1180, height=800, min_size=(820, 600))
        webview.start()
        agent.request_stop()
        t.join(timeout=5)
        return 0
    try:
        asyncio.run(agent.run(open_browser=args.open, handle_signals=True))
    except KeyboardInterrupt:
        pass
    return 0


def cmd_setup(args) -> int:
    cfg = Config.load(args.data_dir)
    from .gestures.model import ensure_model

    ok = True
    try:
        path = ensure_model(cfg.data_dir)
        print(f"✓ hand model: {path}")
    except Exception as exc:
        ok = False
        print(f"✗ hand model: {exc}")
    try:
        import cv2

        cap = cv2.VideoCapture(cfg.gestures.camera_index)
        good, _ = cap.read() if cap.isOpened() else (False, None)
        cap.release()
        print("✓ camera opened" if good else "✗ camera could not be opened (in use, or permission not granted)")
        ok &= bool(good)
    except Exception as exc:
        ok = False
        print(f"✗ camera: {exc}")
    print()
    print(_permission_notes())
    return 0 if ok else 1


def _permission_notes() -> str:
    s = platform.system()
    if s == "Darwin":
        return (
            "macOS permissions (System Settings > Privacy & Security):\n"
            "  • Camera: allow your terminal/Python (prompted on first run)\n"
            "  • Accessibility: allow your terminal/Python so AirCopy can press Cmd+C / Cmd+V\n"
            "  • Local Network: allow when prompted so devices can find each other"
        )
    if s == "Windows":
        return (
            "Windows:\n"
            "  • Settings > Privacy & security > Camera: allow desktop apps\n"
            "  • Allow Python through Windows Defender Firewall on Private networks (prompted on first run)\n"
            "  • Auto-paste can't reach apps running as Administrator unless AirCopy runs elevated too"
        )
    return (
        "Linux:\n"
        "  • install wl-clipboard (Wayland) or xclip (X11)\n"
        "  • your user needs access to /dev/video* (usually the 'video' group)\n"
        "  • auto copy/paste keystrokes work on X11; on Wayland press Ctrl+V yourself"
    )


def cmd_doctor(args) -> int:
    cfg = Config.load(args.data_dir)
    from .clipboard.base import create_backend
    from .clipboard.keys import KeySender
    from .discovery.mdns import local_ipv4_addresses
    from .gestures.model import find_model
    from .security.identity import Identity

    ident = Identity.load_or_create(cfg.data_dir, cfg.device_id)
    cb = create_backend()
    ks = KeySender()
    print(f"AirCopy {__version__} on {platform.system()} {platform.release()} / Python {sys.version.split()[0]}")
    print(f"device       {cfg.device_name}  id={cfg.device_id}  key={ident.fingerprint}")
    print(f"data dir     {cfg.data_dir}")
    print(f"addresses    {', '.join(local_ipv4_addresses())}  peer port {cfg.peer_port}, dashboard 127.0.0.1:{cfg.local_port}")
    print(f"clipboard    {cb.name}: {', '.join(sorted(cb.capabilities))}")
    print(f"keystrokes   {'available' if ks.available else 'unavailable: ' + ks.reason}")
    print(f"hand model   {find_model(cfg.data_dir) or 'missing (run aircopy setup)'}")
    try:
        import mediapipe

        print(f"mediapipe    {mediapipe.__version__}")
    except Exception as exc:
        print(f"mediapipe    not importable: {exc}")
    return 0


def cmd_relay(args) -> int:
    import uvicorn

    from .transfer.relay import create_relay_app

    print(f"AirCopy relay listening on {args.host}:{args.port} (put it behind TLS for internet use)")
    uvicorn.run(create_relay_app(), host=args.host, port=args.port, log_level="info")
    return 0


def _utf8_console() -> None:
    # On Windows, output redirected to a file or pipe uses the legacy code page, where the
    # curly quotes and check marks AirCopy prints would raise UnicodeEncodeError.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def main(argv: list[str] | None = None) -> int:
    _utf8_console()
    ap = build_parser()
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0].startswith("-") and argv[0] not in ("-h", "--help", "--version"):
        argv = ["run", *argv]
    args = ap.parse_args(argv)
    return {"run": cmd_run, "setup": cmd_setup, "doctor": cmd_doctor, "relay": cmd_relay}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
