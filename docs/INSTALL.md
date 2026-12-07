# Installing AirCopy AI on both laptops

Do these steps on **each** computer. Both must be on the same Wi-Fi or LAN for the MVP; for different networks, see [Relay](#optional-relay-for-different-networks).

## Requirements

- Python **3.10–3.12** (MediaPipe wheels are published for these. Check pypi.org/project/mediapipe for newer versions.)
- A webcam
- Node.js 18+ **only** if you want to rebuild the dashboard (a built copy ships in `aircopy/web/dist`)

## Windows 10/11

```powershell
# 1. Get the code and create a virtual environment
cd aircopy
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install (pulls pywin32 for native clipboard support)
pip install -e .

# 3. One-time setup: downloads the hand model (~7.5 MB) and tests the camera
aircopy setup

# 4. Run
aircopy --open
```

On first run, Windows Defender Firewall asks whether Python may communicate. **Tick "Private networks" and allow.** Without this the other laptop can't reach this one.

Or run `scripts\install_windows.ps1`, which does steps 1–3.

## macOS

```bash
cd aircopy
python3.12 -m venv .venv && source .venv/bin/activate
pip install -e .            # pulls pyobjc for NSPasteboard
aircopy setup
aircopy --open
```

Grant these permissions in **System Settings → Privacy & Security**, then restart AirCopy:

1. **Camera:** your terminal app (prompted automatically).
2. **Accessibility:** your terminal app, so AirCopy can press ⌘C and ⌘V and watch for drags to the screen edge.
3. **Input Monitoring:** your terminal app, for screen-edge detection and the ⌘⌥arrow shortcuts.
4. **Local Network:** allow when prompted.

Or run `scripts/install_unix.sh`.

## Linux

```bash
sudo apt install python3-venv python3-tk wl-clipboard xclip   # tk for the overlay; one clipboard tool is enough
cd aircopy && python3 -m venv .venv && source .venv/bin/activate
pip install -e .
aircopy setup
aircopy --open
```

## Pair the two laptops (once)

1. On **Laptop A**, open the dashboard (`http://127.0.0.1:47801`). Go to *Devices → Add a device → Show pairing code*.
2. On **Laptop B**, do one of these:
   - Click **Pair** next to Laptop A under *Nearby, not paired*, then type the code.
   - Or enter A's address (shown under the code) and the code.
   - Or open *Other ways to pair → Scan QR code with camera* and hold A's screen up to B's webcam.
3. Check that both screens show the same **safety number** under the device name.

## First transfer

1. On A, select some text in any app.
2. **Pinch** (thumb and index fingertip together) in front of A's camera. A shows **Holding**.
3. Move your still-pinched hand in front of B's camera, then **open your hand**.
4. The text is pasted into the focused app on B.

## Useful options

```text
aircopy --open               open the dashboard in your browser
aircopy --window             native window (pip install -e ".[window]")
aircopy --name "Desk PC"     name shown to other devices
aircopy --peer-port 47800    LAN port (open it in your firewall)
aircopy --no-camera          buttons only, no gestures
aircopy --no-keys            never press Ctrl/Cmd+C or V for you
aircopy --relay wss://…      use a relay when a direct connection fails
aircopy doctor               print a diagnostics report
```

Settings, keys and paired devices live in `~/.aircopy` (override with `AIRCOPY_HOME`). Received files go to `~/Downloads/AirCopy`.

## Optional: relay for different networks

On a server both laptops can reach:

```bash
pip install -e . && aircopy relay --port 47900
```

Put it behind a TLS reverse proxy (Caddy or nginx) and start each agent with `aircopy --relay wss://relay.example.com`. The relay only forwards encrypted frames; it can't read your content.

## Run as a demo without a webcam or second computer

```bash
# two agents on one machine, simulated clipboards, simulated gesture buttons
AIRCOPY_HOME=/tmp/a aircopy --name A --peer-port 48800 --local-port 48801 --bind 127.0.0.1 --no-discovery --clipboard memory --no-camera --dev --open
AIRCOPY_HOME=/tmp/b aircopy --name B --peer-port 48810 --local-port 48811 --bind 127.0.0.1 --no-discovery --clipboard memory --no-camera --dev --open
```

Under the camera panel, **Demo clipboard** fills the simulated clipboard and the *Simulate* buttons stand in for gestures. Demo mode never presses Ctrl/Cmd+C or V. Pair B with A using address `127.0.0.1`, port `48800`.

## Rebuilding the dashboard

```bash
cd ui && npm install && npm run build      # outputs to aircopy/web/dist
npm run dev                                # hot reload at :5173, proxied to a running agent
```
