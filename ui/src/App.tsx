import { useCallback, useEffect, useRef, useState } from "react";
import { CameraPanel } from "./components/CameraPanel";
import { Devices } from "./components/Devices";
import { HandPanel } from "./components/HandPanel";
import { History } from "./components/History";
import { ScreenEdges } from "./components/ScreenEdges";
import { GestureSettings, PrivacySettings } from "./components/Settings";
import { Transfers, useTransfers } from "./components/Transfers";
import { api, connectEvents, type CameraStatus, type State } from "./lib/api";
import { toastFor, type Toast } from "./lib/toasts";

type Tab = "devices" | "edges" | "history" | "gestures" | "privacy";
const TABS: [Tab, string][] = [
  ["devices", "Devices"],
  ["edges", "Screen edges"],
  ["history", "History"],
  ["gestures", "Gestures"],
  ["privacy", "Privacy and transfers"],
];

export default function App() {
  const [state, setState] = useState<State | null>(null);
  const [camera, setCamera] = useState<CameraStatus>({ running: false });
  const [connected, setConnected] = useState(true);
  const [lastGesture, setLastGesture] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("devices");
  const [toasts, setToasts] = useState<Toast[]>([]);
  const refreshTimer = useRef<number>();
  const toastId = useRef(0);
  const [transfers, onTransferEvent] = useTransfers();

  const notify = useCallback((text: string, tone: Toast["tone"] = "info") => {
    const id = ++toastId.current;
    setToasts((t) => [...t.slice(-3), { id, text, tone }]);
    window.setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), tone === "error" ? 8000 : 5000);
  }, []);

  const refresh = useCallback(() => {
    window.clearTimeout(refreshTimer.current);
    refreshTimer.current = window.setTimeout(() => {
      api
        .state()
        .then((s) => {
          setState(s);
          setCamera((c) => ({ ...s.camera, ...(c.running === s.camera.running ? c : {}) }));
        })
        .catch(() => setConnected(false));
    }, 80);
  }, []);

  useEffect(() => {
    refresh();
    return connectEvents(
      (e) => {
        if (e.type === "hello") {
          const s = e.state as State;
          setState(s);
          setCamera(s.camera);
          return;
        }
        if (e.type === "camera") {
          const { type: _t, ts: _ts, ...rest } = e;
          setCamera(rest as CameraStatus);
          return;
        }
        if (e.type === "gesture") setLastGesture(String(e.gesture));
        onTransferEvent(e);
        if (e.type === "progress") return;
        const t = toastFor(e);
        if (t) notify(t.text, t.tone);
        refresh();
      },
      (open) => {
        setConnected(open);
        if (open) refresh();
      },
    );
  }, [notify, refresh, onTransferEvent]);

  // Theme: explicit choice or follow the OS.
  const theme = state?.settings.theme ?? "system";
  useEffect(() => {
    const root = document.documentElement;
    if (theme === "system") root.removeAttribute("data-theme");
    else root.setAttribute("data-theme", theme);
  }, [theme]);

  if (!state)
    return (
      <main className="boot">
        <p>{connected ? "Connecting to AirCopy…" : "AirCopy isn't running on this computer. Start it with “aircopy”, then reload this page."}</p>
      </main>
    );

  const onError = (m: string) => notify(m, "error");

  return (
    <div className="app">
      <header className="top">
        <div className="brand">
          <Logo />
          <span>AirCopy</span>
        </div>
        <p className="top__device">
          {state.device.name}
          <span className="top__addr">
            {state.device.ip}:{state.device.peer_port}
          </span>
        </p>
        <div className="theme" role="radiogroup" aria-label="Theme">
          {(["light", "dark", "system"] as const).map((t) => (
            <button
              key={t}
              role="radio"
              aria-checked={theme === t}
              className={theme === t ? "is-on" : ""}
              onClick={() => api.patchSettings({ theme: t }).then(refresh).catch((e: Error) => onError(e.message))}
            >
              {t === "system" ? "Auto" : t[0].toUpperCase() + t.slice(1)}
            </button>
          ))}
        </div>
      </header>

      {!connected && <p className="banner">Lost connection to the AirCopy agent. Reconnecting…</p>}

      <div className="stage">
        <HandPanel state={state} onError={onError} />
        <CameraPanel state={state} camera={camera} lastGesture={lastGesture} onError={onError} />
      </div>

      <nav className="tabs" role="tablist" aria-label="Sections">
        {TABS.map(([id, label]) => (
          <button key={id} role="tab" id={`tab-${id}`} aria-selected={tab === id} aria-controls={`panel-${id}`} onClick={() => setTab(id)}>
            {label}
            {id === "devices" && state.devices.trusted.length > 0 && (
              <span className="tabs__count">{state.devices.trusted.filter((d) => d.online).length}/{state.devices.trusted.length}</span>
            )}
          </button>
        ))}
      </nav>

      <div className="panel" role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`}>
        {tab === "devices" && <Devices state={state} notify={notify} />}
        {tab === "edges" && <ScreenEdges state={state} notify={notify} />}
        {tab === "history" && <History state={state} />}
        {tab === "gestures" && <GestureSettings state={state} onError={onError} />}
        {tab === "privacy" && <PrivacySettings state={state} onError={onError} />}
      </div>

      <Transfers items={transfers} />

      <div className="toasts" aria-live="polite">
        {toasts.map((t) => (
          <p key={t.id} className={`toast toast--${t.tone}`} role={t.tone === "error" ? "alert" : "status"}>
            {t.text}
          </p>
        ))}
      </div>
    </div>
  );
}

function Logo() {
  return (
    <svg width="26" height="26" viewBox="0 0 32 32" aria-hidden>
      <circle cx="16" cy="16" r="14" fill="var(--air)" />
      <path d="M9.5 18c2.5-6 10.5-6 13 0" stroke="#fff" strokeWidth="3" fill="none" strokeLinecap="round" />
      <circle cx="16" cy="11" r="2.2" fill="#fff" />
    </svg>
  );
}
