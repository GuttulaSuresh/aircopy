# Platform support: what the OS gives you vs what needs permission

AirCopy keeps three kinds of capability apart, and the dashboard's **Privacy and transfers → What works on this computer** section reports them live.

| | Windows 10/11 | macOS 12+ | Linux (X11) | Linux (Wayland) |
|---|---|---|---|---|
| **Read/write clipboard: text** | Win32 API, no permission | NSPasteboard, no permission | `xclip` | `wl-clipboard` |
| **Rich text (HTML/RTF)** | ✅ CF_HTML + RTF | ✅ public.html + public.rtf | ⚠️ received as plain text | ⚠️ received as plain text |
| **Images** | ✅ CF_DIB + PNG | ✅ PNG + TIFF | ✅ image/png | ✅ image/png |
| **Files and folders** | ✅ CF_HDROP (paste in Explorer) | ✅ file URLs (paste in Finder) | ✅ gnome-copied-files | ✅ gnome-copied-files |
| **Camera** | 🔐 Settings → Privacy → Camera → "Let desktop apps access your camera" | 🔐 Camera permission prompt for Terminal/Python | 🔐 `/dev/video*` access (video group) | same |
| **Synthetic Ctrl/Cmd+C and V** (auto copy/paste) | ✅ no permission. ⚠️ Blocked into apps running as Administrator unless AirCopy is elevated too (UIPI) | 🔐 **Accessibility** permission for the app running AirCopy | ✅ | ❌ blocked by the compositor; AirCopy fills the clipboard and you press Ctrl+V |
| **LAN discovery (mDNS)** | ✅ allow the Python firewall prompt on *Private* networks | 🔐 Local Network prompt (macOS 15+) | ✅ (avahi not required) | ✅ |
| **Inbound peer port 47800** | 🔐 Defender Firewall prompt | 🔐 Firewall prompt if enabled | firewall dependent | firewall dependent |
| **Screen-edge detection** (mouse hook) | ✅ no permission | 🔐 **Input Monitoring** + **Accessibility** for the app running AirCopy | ✅ | ❌ Wayland blocks global hooks: use *Send clipboard* buttons |
| **Edge drop panel** (native drop target) | ✅ OLE drop target via tkdnd | ✅ NSDragging via tkdnd | ✅ XDND | ✅ (XWayland) |
| **Shortcuts** Ctrl+Alt+arrow / ⌘⌥arrow | ✅ | 🔐 Input Monitoring | ✅ | ❌ |
| **Floating overlay** | ✅ Tk | ✅ Tk (python.org builds include it) | ✅ if `python3-tk` is installed | ✅ (XWayland) |

Legend: ✅ OS API, works out of the box · 🔐 needs a one-time user permission · ⚠️ partial · ❌ not possible

## Notes per platform

**Windows** is the primary MVP target. Every clipboard format is handled natively by `aircopy/clipboard/windows.py` (pywin32). Received files are put on the clipboard as a real file drop list with "copy" effect, so Ctrl+V in Explorer copies them.

**macOS:** after granting Accessibility, *restart AirCopy*; macOS only applies the permission to new processes. If you run from a terminal, the permission belongs to that terminal app (Terminal, iTerm, VS Code).

**Linux:** install `wl-clipboard` (Wayland) or `xclip` (X11). Without either, AirCopy falls back to text-only `pyperclip`.

**Mobile (Android/iOS):** not in the MVP. iOS doesn't allow background camera or clipboard access, and Android 10+ restricts background clipboard reads. The roadmap plans foreground companion apps that act as drop targets and sources while open.

## Behaviour when a capability is missing

| Missing | What AirCopy does |
|---|---|
| Keystroke permission | Grab uses whatever is already on the clipboard (copy it yourself first). Drop writes the clipboard and the toast says "Press Ctrl+V". |
| Camera or model | Dashboard buttons (*Grab clipboard*, *Drop here*, *Send clipboard*) work identically |
| mDNS | Pair by typing the IP address shown on the other dashboard |
| Direct LAN path | Uses the relay if configured (`--relay`) |
