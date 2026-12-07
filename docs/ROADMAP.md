# Roadmap

## v0.2: hardening (next 4–6 weeks)
- **PAKE pairing** (CPace or SPAKE2) so a typed code resists offline brute force without comparing safety numbers
- **Packaged installers:** a Tauri shell wrapping the same React UI with the agent as a signed sidecar (MSI, DMG); tray icon; start at login
- Lite model selection and frame skipping on battery; GPU delegate where available
- Clipboard sequence watching on Windows for instant capture (no 450 ms wait)
- Resume interrupted file transfers; parallel chunk streams for large folders
- Windows: optional elevated helper so auto-paste reaches Administrator apps

## v0.3: smarter spatial interaction
- **Direction-aware targeting:** the swipe direction picks the paired device placed on that side (layout set once in the dashboard)
- **Hand re-identification** across cameras with a hand-shape embedding, so only the person who grabbed can drop
- **Custom gestures:** record 10 samples, train a small landmark MLP on-device (ONNX Runtime), bind to any action
- Two-hand gestures: drop to *all* devices, or "show me what I'm holding"
- On-screen drop animation: a ghost of the content follows the hand on the target screen

## v0.4: more devices and networks
- **WebRTC data channels** with ICE/STUN for NAT traversal, so the relay becomes a TURN fallback only
- **Android companion app:** CameraX + MediaPipe, foreground drop target and source
- **iOS companion app:** foreground only, using the share sheet and paste-permission prompts
- Browser extension as a source and target for web apps

## v0.5: teams and enterprise
- Device groups ("my devices", "meeting room")
- MDM-deployable policies: disable files, size caps, allowed networks, mandatory sensitive confirmation
- DLP hooks (call an org classifier before sending)
- Audit log export (metadata only)

## Research
- Depth-camera and multi-camera calibration for continuous hand tracking between screens
- Gaze plus gesture: look at a window to choose where it drops
- Accessibility: head and face gestures for users with limited hand mobility
