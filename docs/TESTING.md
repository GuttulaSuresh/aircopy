# Testing

```bash
pip install -e ".[dev]"
pytest                    # everything (≈35 s, 116 tests)
pytest tests/unit         # fast, pure logic
pytest tests/integration  # real agents over loopback
pytest -m e2e             # separate processes + browser
```

The suite needs no webcam, no display and no second machine. The camera is replaced by synthetic landmarks or simulated gesture events. The OS clipboard is replaced by the in-memory backend. **Everything else (crypto, pairing, sockets, protocol, file I/O, HTTP API, dashboard) is the production code path.**

## Unit tests (`tests/unit`, 64 tests)

| File | Covers |
|---|---|
| `test_classifier.py` | Pinch, fist, open hand and neutral poses at 0.4×–2.2× scale and under translation; configurable pinch threshold; half-open hands never count as a release; malformed input |
| `test_state_machine.py` | Single event per held pose, stability frames, confidence gate, release arming and its expiry, cooldowns, hand-loss reset, swipe direction (mirrored), no swipe while carrying |
| `test_engine.py` | MediaPipe result → observation → events; preview rendering; missing-model error; QR detection from a camera frame |
| `test_security.py` | AES-GCM round trip, tamper, replay, reflection and wrong-session rejection; symmetric link key; pairing success, wrong-code lockout, expiry, closed window; QR URI parsing; safety number; identity persistence; sensitive-content detection, positive and negative |
| `test_clipboard_and_config.py` | Kind detection; folder walking; size limit; path-traversal rejection; frame packing; config validation and persistence; history privacy and TTL |

## Integration tests (`tests/integration`, 19 tests)

Each test starts real `Agent` instances (both uvicorn servers) on random loopback ports.

- Pairing: mutual trust, wrong code, QR key pinning against a tampered key
- **Full gesture flow:** pinch on A, carry to B (pinch is not a re-grab), open hand on B, clipboard written, A notified, history on both sides
- Rich text (HTML + RTF) preserved
- Unarmed open hand doesn't paste
- Releasing over the source cancels and withdraws from peers
- Swipe-left cancel
- Large text (> inline limit) is pulled on demand
- Image transfer (PNG with alpha)
- Folder transfer: multi-chunk, SHA-256 verified, structure kept, name-collision renaming, no leftover partial files
- Sensitive content waits for confirmation, previews hidden
- Three devices: first drop wins, others withdrawn
- Push to a specific device
- An unpaired or forged-key device can't talk
- Offer expiry
- **Relay fallback** with direct paths made unreachable
- Local API: CSRF header, Origin and Host (DNS rebinding) guards
- Peer port exposes no controls

## End-to-end tests (`tests/e2e`, 3 tests)

Two `python -m aircopy run` **processes**, started exactly as a user would, then:

- Text flow through HTTP and simulated gestures
- Folder of binary files
- **Dashboard flow in Chromium (Playwright):** *Grab clipboard* on A's dashboard, B's dashboard shows **Ready to drop**, *Drop here* on B, toast, A returns to **Empty**, history entry, and B's clipboard verified. Skips if Playwright isn't installed.

Each process must also shut down cleanly on SIGTERM.

## Manual test plan (real hardware)

| # | Step | Expected |
|---|---|---|
| M1 | `aircopy setup` on both | Model downloaded, camera opened |
| M2 | Pair with a code, then unpair and re-pair with a QR code scanned by the webcam | Same safety number on both; device online |
| M3 | Notepad on A: select text, pinch; on B focus Notepad, open hand | Text pasted on B within ~1 s of opening |
| M4 | Word on A (bold and colour), drop into Word on B | Formatting kept |
| M5 | Screenshot (Win+Shift+S) on A, drop into Paint on B | Image pasted |
| M6 | Select a folder in Explorer on A, drop on B with Explorer focused | Folder copied in, also in Downloads/AirCopy |
| M7 | Wave an open hand at B with nothing grabbed | Nothing happens |
| M8 | Pinch on A, open the hand over A again | "Released here, transfer cancelled" |
| M9 | Hold a pinch for 10 s | Exactly one grab |
| M10 | Copy `password: hunter2hunter2`, pinch | Confirmation required on A |
| M11 | Turn the camera off from the dashboard | Webcam light off; buttons still work |
| M12 | Windows → macOS and macOS → Windows (repeat M3–M6) | Same results; files appear in Finder |
| M13 | Disconnect B's Wi-Fi mid-transfer of a 300 MB folder | Error toast on B; no partial files; A offer expires |
| M14 | Lighting: dim room, back-lit window | Gestures still detected; adjust pinch sensitivity if needed |

## Screen-edge tests (added 2026-11-05)

| File | Covers |
|---|---|
| `tests/unit/test_edge.py` (18) | Edge hit-testing incl. multi-monitor seams, drag vs click, show/hide hysteresis, unconfigured edges ignored, panel placement kept on screen, drop parsing (paths vs text), layout settings, camera off by default, sync key robust to CRLF/HTML rewrites |
| `tests/integration/test_edges.py` (10) | Edge drop of text and folders between real agents, byte progress on both sides, three sends in a row, unreachable device reported, the dashboard's send-to-edge endpoint, EdgeService drop/shortcut wiring, mouse events driving the panel, clipboard sharing without echo, sharing respects each device's setting and never sends secrets |
| `tests/e2e/test_e2e_processes.py` (+1) | Place a device in *Screen edges* in a real browser, press *Send clipboard*, content arrives on the other agent process |

Not covered automatically: the drop panel window itself (Tk + tkdnd needs a desktop session) and the OS mouse hook. Check them by hand: M15 drag a file to the configured edge on Windows, M16 on macOS after granting Input Monitoring, M17 drag selected text from a browser to the edge.
