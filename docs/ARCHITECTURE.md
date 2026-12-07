# AirCopy AI: System Architecture

## 1. Overview

Each computer runs one **AirCopy agent**, a single Python process. Agents talk to each other directly over the LAN (or through an optional relay). Every agent serves its own dashboard on `127.0.0.1`.

![Architecture diagram](architecture.svg)

```mermaid
flowchart LR
  subgraph A["Laptop A (source)"]
    CAM_A[Webcam] --> GE_A[Gesture engine<br/>MediaPipe + classifier + state machine]
    GE_A -->|pinch / fist| CO_A[Coordinator]
    CB_A[Clipboard service<br/>Win32 / AppKit / wl-clipboard] <--> CO_A
    KS_A[Key sender<br/>Ctrl/Cmd+C] --> CB_A
    CO_A <--> PEER_A[Peer server :47800<br/>pairing + encrypted WS]
    UI_A[Dashboard<br/>React, 127.0.0.1:47801] <--> API_A[Local API + events]
    API_A <--> CO_A
  end
  subgraph B["Laptop B (destination)"]
    CAM_B[Webcam] --> GE_B[Gesture engine]
    GE_B -->|open hand after closed| CO_B[Coordinator]
    CO_B --> CB_B[Clipboard service]
    CO_B --> KS_B[Key sender<br/>Ctrl/Cmd+V]
    CO_B <--> PEER_B[Peer server :47800]
    UI_B[Dashboard] <--> API_B[Local API] <--> CO_B
  end
  PEER_A <== "offer / pull / consumed / withdraw<br/>AES-256-GCM, keys from pairing" ==> PEER_B
  MDNS((mDNS<br/>_aircopy._tcp)) -.discovery.- PEER_A
  MDNS -.discovery.- PEER_B
  RELAY[(Optional relay<br/>forwards ciphertext only)] -.fallback.- PEER_A
  RELAY -.fallback.- PEER_B
```

## 2. The six services

| # | Service | Code | Responsibility |
|---|---|---|---|
| 1 | Hand gesture recognition engine | `aircopy/gestures/` | Webcam capture (OpenCV), 21-point hand landmarks (MediaPipe HandLandmarker, VIDEO mode), static pose classification, debouncing state machine, swipe detection, preview rendering, QR scanning |
| 2 | Clipboard and file capture | `aircopy/clipboard/` | Platform-neutral `ClipItem`; native backends for Windows, macOS and Linux, plus a text-only fallback; synthetic Ctrl/Cmd+C and V |
| 3 | Device discovery and pairing | `aircopy/discovery/`, `aircopy/security/pairing.py` | mDNS advertising and browsing; code/QR pairing with mutual proof; trust store |
| 4 | Secure content transfer | `aircopy/transfer/` | Authenticated handshake, AES-GCM framed channel, the peer protocol, relay |
| 5 | Target paste and file receive | `aircopy/core/coordinator.py` | Offers, carry/drop logic, pulling large items, safe file writes, clipboard write and auto-paste |
| 6 | UI and settings dashboard | `ui/`, `aircopy/api/local_api.py` | React/TypeScript dashboard, REST and WebSocket events, settings persistence |

`aircopy/app.py` wires everything together and runs two servers in one asyncio loop:

| Server | Bind | Exposes |
|---|---|---|
| Peer server | `0.0.0.0:47800` (configurable) | `GET /pair/info`, `POST /pair/request`, `WS /peer` (encrypted) |
| Local server | `127.0.0.1:47801` only | Dashboard, `/api/*` controls, `/api/events` WebSocket, MJPEG camera preview |

## 3. Gesture pipeline

```
camera frame (640x480, newest only: CAP_PROP_BUFFERSIZE=1)
  -> MediaPipe HandLandmarker (VIDEO mode, 1 hand)      ~10-25 ms on a laptop CPU
  -> classify(landmarks)  pure function, ~0.1 ms
       palm = |wrist - middle MCP|               (scale invariance)
       ext(f) = (|wrist-tip| - |wrist-pip|) / palm
       FIST       all 4 fingers ext < 0.02
       PINCH      |thumb tip - index tip| / palm < pinch_threshold (0.33)
       OPEN_PALM  all 4 ext > 0.12 and thumb spread > 0.45
  -> GestureStateMachine
       confidence gate -> N stable frames -> edge trigger -> cooldown
       OPEN_PALM carries after_closed if a pinch/fist was held within 2.5 s
       swipe = palm-x velocity > 1.6 palm widths/s over 350 ms (mirrored to the user's view)
  -> GestureEvent -> Coordinator (via run_coroutine_threadsafe)
```

**How accidental and duplicate triggers are prevented:**
1. A frame below the confidence threshold counts as "no gesture".
2. A gesture must agree for 4 consecutive frames (about 130 ms at 30 fps).
3. Events are edge-triggered, so holding a pinch fires once.
4. A per-gesture cooldown applies (1.2 s).
5. A release only pastes if armed by a preceding closed hand.
6. A device holding a fresh incoming offer treats a pinch as "carrying", not as a new grab.
7. A grab on a device that is already holding is ignored.

## 4. Interaction protocol

```mermaid
sequenceDiagram
  participant U as User
  participant A as Agent A (source)
  participant B as Agent B (target)
  participant C as Agent C (other paired)
  U->>A: select text, pinch
  A->>A: Ctrl/Cmd+C, read clipboard, sensitive check
  par offer to every paired device
    A->>B: offer{id, meta, inline content if small, ttl}
    A->>C: offer{...}
  end
  B-->>A: ack
  U->>B: hand arrives closed (carrying), then opens
  alt large item / files
    B->>A: pull{id}
    A->>B: pull_begin, file_begin, chunk*, file_end{sha256}, pull_end
  end
  B->>B: write clipboard, Ctrl/Cmd+V
  B->>A: consumed{id}
  A->>C: withdraw{id}
```

Messages are JSON headers plus a raw binary body, inside one encrypted WebSocket binary frame each. Items up to 512 KB travel inside the offer, so a drop needs no extra round trip. Larger items and all files are pulled only by the device where you actually release, so bandwidth isn't wasted broadcasting to every device. Files stream in 1 MB chunks with a SHA-256 check per file. They are written as `*.aircopy-part` and renamed only after verification. Paths from peers are sanitised (`safe_rel_path` plus a resolve-inside-root check), so a malicious peer can't write outside the receive folder.

## 5. Security design

| Concern | Mechanism |
|---|---|
| Device identity | Long-term X25519 key per device (`identity.key`, mode 0600) |
| Pairing | One-time 8-character code (about 40 bits), 5-minute window, 5 attempts. Joiner and host each prove the code with HMAC over HKDF(ECDH, code), bound to both IDs and keys. QR pairing pins the host public key, so MITM is impossible. A 6-digit safety number lets users compare both screens |
| Link key | HKDF(X25519(static, static)), per device pair |
| Session keys | HKDF(link key, client nonce ‖ server nonce): two directional AES-256-GCM keys per connection |
| Authentication | The first encrypted frame from each side must decrypt under the link key; unknown devices are refused at `hello` |
| Replay / reorder / reflection | Strictly increasing per-direction counter used as the GCM nonce; separate keys per direction |
| LAN exposure | Peer port exposes only public pairing info, pairing, and the encrypted channel |
| Local API | Bound to 127.0.0.1; Host-header check (DNS rebinding); mutating calls require the `X-AirCopy` header (CSRF); WebSocket Origin check |
| Relay | Forwards ciphertext only; can't read or forge content |
| Sensitive content | Heuristics (keys, tokens, card numbers via Luhn, SSNs, `password=`) trigger a confirmation and hide previews |
| Data at rest | Nothing stored except settings, keys and the trust list. History is in memory with a TTL. Camera frames never leave the process |

**Known limitations, by design for the MVP:**
- With manual code entry, an active attacker who intercepts `/pair/info` could brute-force the 40-bit code offline from one proof. QR pairing or comparing the safety number defeats this; a PAKE (CPace/SPAKE2) is on the roadmap.
- Any process running as the same OS user can call the local API, the same trust boundary as the clipboard itself.

## 6. Latency budget (text, same Wi-Fi)

| Step | Typical |
|---|---|
| Gesture stable (4 frames at 30 fps) | 130 ms |
| Ctrl/Cmd+C plus clipboard change wait | 50–450 ms (returns as soon as the clipboard changes) |
| Offer to N peers (parallel, new TLS-free WS plus handshake) | 10–40 ms LAN |
| Release recognised on target | 130 ms |
| Clipboard write plus Ctrl/Cmd+V | ~60 ms |

The network is a small fraction of the time; the hand's travel time dominates.

## 7. Technology choices

| Choice | Why | Alternatives considered |
|---|---|---|
| **Python agent** | MediaPipe, OpenCV and the native clipboard bindings (pywin32, pyobjc) are first-class in Python; one language for CV and systems code | Rust/Tauri core with a Python sidecar: two runtimes for an MVP |
| **MediaPipe HandLandmarker (Tasks API)** | 21 3-D landmarks, real-time on CPU, no GPU needed, runs fully offline. The legacy `mp.solutions` API is gone in current releases | Custom ONNX model: needs a dataset; future option for custom gestures |
| **Rule-based classifier on landmarks** | Transparent, tunable from the UI, scale and translation invariant, no training data | Small MLP on landmarks: roadmap, for user-recorded custom gestures |
| **FastAPI + uvicorn** | Async HTTP and WebSocket in one stack; both servers share one event loop | Node.js: would split CV and networking across runtimes |
| **WebSockets + application-layer AES-GCM** | Works on any LAN without certificates; the same channel works through a dumb relay; end-to-end, not hop-by-hop | TLS with pinned self-signed certs: equivalent, but awkward through relays. WebRTC data channels: needs signalling and is heavy for a Python MVP; roadmap for NAT traversal |
| **X25519 / HKDF / AES-GCM (pyca/cryptography)** | Modern, audited primitives | NaCl: equivalent |
| **mDNS (python-zeroconf)** | Zero-config discovery, the same mechanism AirDrop/AirPlay-class products use | UDP broadcast: less standard |
| **React + TypeScript + Vite** | Typed, fast, produces a static bundle the agent serves | — |
| **Browser / pywebview shell** | No extra toolchain for an MVP; `--window` gives a native window | Tauri: planned, wrapping the same UI with the agent as a sidecar |
