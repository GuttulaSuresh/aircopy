# AirCopy

**Drag something to the edge of one screen and it appears on the laptop next to it. Or pinch to grab and open your hand to drop.**

AirCopy moves text, formatted text, links, code, images, files and whole folders between computers with hand gestures seen by each computer's webcam. There's no email, no chat-to-self, and no keyboard shortcuts on either end.

```
 Laptop A                                   Laptop B
 ┌─────────────┐   pinch      encrypted     ┌─────────────┐  open hand
 │ select text │ ─────────▶   offer  ────▶  │ Ready to    │ ──────────▶ pasted into
 │  "Holding"  │              (LAN)         │ drop        │             the active app
 └─────────────┘                            └─────────────┘
```

## Screenshots

On-screen effects, drawn by the real overlay code (`aircopy/shell/scene.py`):

| Laptops connect | Drag toward the edge |
|---|---|
| ![Connect glow](docs/screenshots/effect-connect.png) | ![Drag to edge](docs/screenshots/effect-drag-to-edge.png) |
| **Big file sending** | **Lands on the other laptop** |
| ![Sending with progress](docs/screenshots/effect-sending.png) | ![Ready to paste](docs/screenshots/effect-ready-to-paste.png) |

The dashboard, from two paired demo agents (see *Try it without hardware* below):

| Devices | Screen edges |
|---|---|
| ![Devices](docs/screenshots/dashboard-devices.png) | ![Screen edges](docs/screenshots/dashboard-screen-edges.png) |
| **History (sender)** | **History (receiver)** |
| ![History on the sender](docs/screenshots/dashboard-history-sender.png) | ![History on the receiver](docs/screenshots/dashboard-history-receiver.png) |
| **Gestures** | **Privacy** |
| ![Gesture settings](docs/screenshots/dashboard-gestures.png) | ![Privacy settings](docs/screenshots/dashboard-privacy.png) |

## Quick start (each computer)

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .\.venv\Scripts\Activate.ps1
pip install -e .
aircopy setup        # downloads the hand model, checks the camera and permissions
aircopy --open       # starts the agent and opens the dashboard
```

Then pair once: **Devices → Show pairing code** on one computer, and enter the code (or scan the QR code with the webcam) on the other. Full guide: [docs/INSTALL.md](docs/INSTALL.md).

**Try it without hardware:** two agents on one machine with simulated clipboards and gesture buttons:

```bash
AIRCOPY_HOME=/tmp/a aircopy --name A --peer-port 48800 --local-port 48801 --bind 127.0.0.1 --no-discovery --clipboard memory --no-camera --dev --open
AIRCOPY_HOME=/tmp/b aircopy --name B --peer-port 48810 --local-port 48811 --bind 127.0.0.1 --no-discovery --clipboard memory --no-camera --dev --open
```

## Screen edges (default)

1. Pair the laptops once (**Devices → Show pairing code**).
2. In **Screen edges**, drag each paired device to the side of this screen where it really sits.
3. Drag files, folders, selected text or images to that edge. A drop panel appears there while you drag; let go on it.
4. The other laptop saves files in `Downloads/AirCopy` and puts the content on its clipboard, ready to paste.

| Also | How |
|---|---|
| Send your clipboard | **Ctrl+Alt+arrow** (Mac: **⌘⌥arrow**), or *Send clipboard* in the dashboard |
| Shared clipboard | *Screen edges → Share my clipboard automatically*, on both laptops. Passwords, keys and files are never shared automatically |

### What you see on screen

AirCopy lives in the tray (Windows) or menu bar (Mac). You don't need the dashboard day to day.

| When | Both laptops show |
|---|---|
| The other laptop connects | a soft blue-violet glow along the facing edges, in sync, then "Connected to …" and a thin line that stays |
| You drag toward that edge | the edge glows brighter as you get closer, and a drop card opens |
| A transfer runs | light flows out of the edge on one screen and in on the other; big files show a progress bar |
| It lands | "Ready to paste" (or "Pasted") on the receiver, "Sent to …" on the sender |
| The other laptop leaves | the line fades and a short "disconnected" card shows |

Every animation is triggered by a real event; nothing plays on a timer. When nothing is happening the overlay windows are hidden and draw nothing. If your system has *Reduce motion* turned on (Windows: Settings → Accessibility → Visual effects → Animation effects off; Mac: Accessibility → Display → Reduce motion), the glows fade instead of moving. Turn all of it off with `aircopy run --no-tray`.

The drop card is a real native drop target (OLE on Windows, NSDragging on macOS; Qt, with tkdnd as a fallback). What AirCopy does **not** do yet is carry the same drag onto the other screen: that needs the mouse itself to move between computers (planned, see docs/ROADMAP.md).

## Gestures (optional, camera off by default)

Turn the camera on from the dashboard to use gestures.

| Gesture | Default action |
|---|---|
| **Pinch** (thumb and index tips touching) | Grab: copies the current selection and offers it to your paired devices |
| **Fist** | Grab (alternative) |
| **Open hand**, after a pinch or fist | Drop: pastes into the focused app (or put it back, if over the source) |
| **Swipe left** | Cancel the transfer |

All bindings, sensitivities and timings are adjustable under **Gestures**. An open hand only drops if the camera saw your closed hand first, so waving never pastes by accident.

## What's in the box

```
aircopy/
├── aircopy/                     Python agent (one per computer)
│   ├── __main__.py              CLI: run | setup | doctor | relay
│   ├── app.py                   wires the services, runs both servers
│   ├── config.py                persistent settings (~/.aircopy/config.json)
│   ├── shell/                   tray / menu-bar icon, edge glow, drop card (Qt, own process)
│   │   ├── scene.py               every effect, drawn with QPainter (also renders the preview video)
│   │   ├── app.py                 overlay windows per screen, drop card, tray menu
│   │   ├── bridge.py              real events -> animations, connect sync with the peer
│   │   └── client.py              agent-side handle on the shell process
│   ├── edge/                    screen-edge detection, drop panel fallback, shortcuts, clipboard sync
│   ├── overlay.py               fallback status pill (Tk) when Qt is missing
│   ├── gestures/                ① hand gesture recognition engine
│   │   ├── engine.py              webcam + MediaPipe HandLandmarker loop, preview, QR scan
│   │   ├── classifier.py          landmark rules: pinch / fist / open hand
│   │   ├── state_machine.py       debouncing, edge triggers, cooldown, release arming, swipes
│   │   └── model.py               model download
│   ├── clipboard/               ② clipboard and file capture
│   │   ├── item.py                platform-neutral ClipItem, folder walking, path safety
│   │   ├── windows.py             Win32: text, CF_HTML, RTF, DIB/PNG, CF_HDROP
│   │   ├── macos.py               NSPasteboard: text, HTML, RTF, PNG/TIFF, file URLs
│   │   ├── linux.py               wl-clipboard / xclip
│   │   ├── textonly.py, memory.py fallbacks and test backend
│   │   └── keys.py                synthetic Ctrl/Cmd+C and V
│   ├── discovery/mdns.py        ③ zero-config LAN discovery
│   ├── security/                ③ pairing, identity, crypto, trust, sensitive-content detection
│   ├── transfer/                ④ encrypted channel, peer client, relay
│   ├── core/                    ⑤ coordinator (grab/carry/drop protocol), events, history
│   ├── api/                     peer (LAN) and local (dashboard) HTTP/WebSocket APIs
│   └── web/dist/                built dashboard
├── ui/                          ⑥ React + TypeScript dashboard (Vite)
├── tests/                       unit (95), integration (31), end-to-end (4)
├── scripts/                     install helpers for Windows and macOS/Linux
└── docs/                        PRD, architecture, install, platform support, testing, troubleshooting, roadmap
```

## Documentation

- [Product requirements (PRD)](docs/PRD.md)
- [System architecture, protocol, security and stack rationale](docs/ARCHITECTURE.md)
- [Installation on both laptops](docs/INSTALL.md)
- [Platform support: OS APIs vs permissions](docs/PLATFORM_SUPPORT.md)
- [Testing (automated and manual)](docs/TESTING.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)
- [Roadmap](docs/ROADMAP.md)

## Privacy and security in one paragraph

Camera frames are processed on the computer that captured them and never leave it. Devices must be paired explicitly, by a one-time code or by a QR code that pins the other device's key. Every transfer is end-to-end encrypted with AES-256-GCM, using keys derived from X25519 key agreement, and goes only to paired devices. Passwords, keys and card numbers need your confirmation before they leave. History is kept in memory only and expires after 10 minutes (configurable). The control dashboard is reachable only from the same computer.

## Development

```bash
pip install -e ".[dev]" && pytest          # 130 tests, no webcam needed
cd ui && npm install && npm run dev        # dashboard with hot reload (proxied to a running agent)
```

MIT licensed.
