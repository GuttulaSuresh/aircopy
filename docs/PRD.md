# AirCopy AI: Product Requirements Document

**Status:** MVP implemented (v0.1.0) · **Owner:** Product/Engineering · **Last updated:** 2026-11-01

## 1. Problem

Moving a snippet, a screenshot or a folder between two computers on the same desk means email, chat-to-self, a USB stick or a cloud folder. Each takes 4–10 interactions and leaves copies on third-party servers. Existing "universal clipboards" (Apple Continuity, Windows Phone Link, KDE Connect) are ecosystem-locked or need a keyboard shortcut and a menu on both ends.

## 2. Vision

Pick up information from one screen with your hand and drop it onto another. *Pinch over laptop A, open your hand over laptop B, and it's pasted.*

## 3. Target users and scenarios

| Persona | Scenario |
|---|---|
| Developer with a work laptop and a personal desktop | Move a stack trace, a URL or a code snippet into the other machine's IDE |
| Designer with a MacBook and a Windows render box | Drop an exported PNG or a folder of assets onto the other screen |
| Presenter or teacher | Grab a link on the lectern PC and drop it onto the projector laptop |
| Accessibility-minded user | Copy across machines without precise mouse and keyboard sequences |

## 4. Goals and non-goals

**Goals (MVP)**
- G1. Gesture copy on device A and gesture paste on device B, working end to end on the same Wi-Fi, Windows to Windows first.
- G2. Text, rich text, URLs, code, images, files and folders.
- G3. Secure by default: explicit pairing, end-to-end encryption, local-only vision.
- G4. No accidental pastes, no duplicate transfers.
- G5. Fully usable without gestures (dashboard buttons) as an accessibility and recovery path.

**Non-goals (MVP)**
- Tracking a hand continuously *between* cameras, which is physically unreliable with laptop webcams. The MVP uses explicit pairing plus per-device detection: grab here, release there.
- Native mobile apps (roadmap), clipboard sync without a gesture, cloud storage.

## 5. Functional requirements

| ID | Requirement | Priority | MVP status |
|---|---|---|---|
| F1 | Detect a hand in real time from the webcam | P0 | ✅ MediaPipe HandLandmarker, VIDEO mode |
| F2 | Recognise pinch, fist (grab), open hand (release), swipe left/right, cancel | P0 | ✅ |
| F3 | Confidence thresholds, stability frames, cooldowns, configurable in the UI | P0 | ✅ |
| F4 | Customisable gesture→action bindings | P1 | ✅ |
| F5 | Capture the current selection (synthetic Ctrl/Cmd+C) or the existing clipboard | P0 | ✅ |
| F6 | Paste into the active app (synthetic Ctrl/Cmd+V) or leave on the clipboard | P0 | ✅ |
| F7 | Pair devices with a code or QR code (scannable by the other laptop's webcam) | P0 | ✅ |
| F8 | Discover nearby devices automatically | P1 | ✅ mDNS |
| F9 | Encrypted transfer between paired devices only | P0 | ✅ X25519 + AES-256-GCM |
| F10 | Transfer across networks via an optional relay | P2 | ✅ self-hosted relay, E2E encrypted |
| F11 | Multiple paired devices; the first device to receive the drop wins and the others are withdrawn | P1 | ✅ |
| F12 | Floating on-screen indicator for holding, carrying and delivered | P1 | ✅ Tk overlay plus dashboard |
| F13 | Transfer history, user-controlled, auto-expiring | P1 | ✅ in-memory with TTL |
| F14 | Confirmation for sensitive content | P1 | ✅ |
| F15 | Light and dark themes | P2 | ✅ |
| F16 | Files and folders with structure preserved | P1 | ✅ chunked, SHA-256 verified |

## 6. Non-functional requirements

| Area | Target | MVP |
|---|---|---|
| Gesture-to-action latency | < 250 ms after the pose is held | ~130 ms (4 frames at 30 fps) |
| Text transfer, LAN | < 100 ms network time | ~10–40 ms |
| False paste rate | ≈ 0 without a deliberate close→open | Release arming plus edge triggering |
| CPU | < 25 % of one core while idle | float16 model, 640×480, 1 hand, newest frame only |
| Privacy | Frames never leave the device | Enforced; preview served on localhost only |
| Reliability | Survives IP changes and restarts | Address refreshed on every authenticated contact; mDNS; persistent trust |

## 7. UX flow

1. **Install and first run:** `aircopy setup` downloads the 7.5 MB model and checks camera permission. The dashboard opens.
2. **Pair (once):** on A click *Show pairing code*; on B enter the code or scan A's QR code with B's webcam. Both show the same 6-digit safety number.
3. **Use:**
   1. Select something on A.
   2. Pinch. A's panel turns saffron (**Holding**), and B's turns blue (**Ready to drop**).
   3. Move your hand to B. B sees the closed hand ("carrying").
   4. Open your hand. The content is pasted on B. A shows "Dropped on B".
4. **Escape hatches:**
   - Open the hand back over A, which puts the content back.
   - Swipe left to cancel.
   - Do nothing for 45 s and the offer expires.
   - Use the *Grab clipboard*, *Drop here* and *Send clipboard* buttons.

## 8. Success metrics

- Time from selection to paste on the other device: < 3 s median.
- Unintended paste reports per 100 transfers: < 1.
- Pairing completion rate: > 90 % on the first attempt.
- 7-day retention of users who completed one transfer.

## 9. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Webcam lighting or angle hurts accuracy | Tunable thresholds, live preview with skeleton, button fallback |
| OS blocks synthetic keystrokes (macOS Accessibility, Wayland, elevated apps on Windows) | Detected and reported in "What works on this computer"; content still lands on the clipboard |
| Firewall blocks the peer port | Install docs, `aircopy doctor`, relay fallback |
| Users fear an always-on camera | Local processing, one-click camera off, clear privacy copy |

## 10. Release plan

| Phase | Scope | Status |
|---|---|---|
| 1 | Pinch and release detection from the webcam | ✅ |
| 2 | Native clipboard read/write (plain text) | ✅ |
| 3 | Secure pairing and transfer between two laptops | ✅ |
| 4 | Gestures combined with transfer and auto-paste | ✅ |
| 5 | Images, files, visual feedback, customisation, reliability | ✅ |

Platform order: Windows→Windows, then Windows↔macOS, then macOS→macOS. Linux works with documented Wayland limits. See [ROADMAP.md](ROADMAP.md) for what comes next.
