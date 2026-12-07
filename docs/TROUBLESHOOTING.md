# Troubleshooting

Run `aircopy doctor` first. It reports addresses, ports, the clipboard backend, keystroke availability, the hand model and the MediaPipe version.

## Gestures

| Symptom | Fix |
|---|---|
| "Hand model not found" | `aircopy setup`. Behind a proxy, download `hand_landmarker.task` from the URL printed and save it to `~/.aircopy/models/` |
| "Could not open camera 0" | Close Teams, Zoom or the Camera app; grant camera permission; try *Gestures → Camera number* = 1 |
| Camera on but "No hand in view" | More light in front of you (not behind); keep the hand 30–80 cm from the camera; palm facing the camera |
| Pinch not recognised | Raise *Pinch sensitivity*; check the live readout says "Pinch" while you pinch |
| Too many accidental grabs | Raise *Steady frames* to 6–8 and *Minimum confidence* to 0.75 |
| Open hand doesn't paste | B must see your **closed** hand first (that arms the release). Bring the hand in pinched or as a fist, then open. Or turn off *Drop only after a closed hand* |
| Swipes trigger by accident | Raise *Swipe speed*, or set swipes to *Do nothing* |
| `ImportError: mediapipe` / no wheel for your Python | Use Python 3.10–3.12 in a venv |

## Pairing and connectivity

| Symptom | Fix |
|---|---|
| Other device not under *Nearby* | mDNS is blocked on many corporate and guest Wi-Fi networks. Pair by address: type the IP shown under the code |
| "could not reach 192.168.x.x:47800" | Firewall. Windows: *Allow an app through firewall → Python → Private*. Test with `curl http://<ip>:47800/pair/info` from the other machine |
| "wrong pairing code" | Codes expire after 5 minutes and lock after 5 wrong tries. Click *Show pairing code* again |
| "public key does not match the QR code" | Something between the devices answered for the host. Don't continue on that network |
| Device shows Offline after an IP change | It comes back automatically on the next contact (mDNS or its next ping, within 10 s). Otherwise unpair and re-pair |
| Wi-Fi with client isolation (hotels, guest networks) | Devices can't see each other. Use a hotspot or the relay |
| Different networks | `aircopy relay` on a reachable server plus `--relay wss://…` on both laptops |

## Copy and paste

| Symptom | Fix |
|---|---|
| "Nothing to copy" | Select something first. With auto copy unavailable, press Ctrl/Cmd+C yourself before pinching |
| Grab sends old clipboard content instead of the selection | Auto copy needs keystroke permission (macOS Accessibility); restart AirCopy after granting it |
| Content arrives but isn't pasted | Same permission on the target. On Wayland press Ctrl+V. On Windows the target app may be running as Administrator |
| Paste lands in the AirCopy dashboard | Click into the target app before dropping; auto-paste goes to the focused window |
| Formatting lost on Linux | Linux clipboard tools serve one format at a time, so rich text arrives as plain text |
| Files don't paste in Explorer or Finder | They're always saved in `~/Downloads/AirCopy` (configurable). Open that folder |
| "Selection is larger than the … MB limit" | Raise *Largest transfer* under Privacy and transfers |
| "checksum mismatch" | The network dropped data mid-transfer; grab again |

## Dashboard

| Symptom | Fix |
|---|---|
| "AirCopy isn't running on this computer" | Start `aircopy`; check nothing else uses port 47801 (`--local-port` to change) |
| Blank page or "dashboard has not been built" | `cd ui && npm install && npm run build` |
| 403 "forbidden host" | Open it as `http://127.0.0.1:47801` or `http://localhost:47801`, not via the LAN IP (the control API is local-only by design) |

## Logs

`aircopy -v` prints debug logs (handshakes, relay, gestures) to the terminal.
