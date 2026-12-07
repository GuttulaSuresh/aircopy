import { useEffect, useState } from "react";
import { api, type NearbyDevice, type State } from "../lib/api";

type Notify = (text: string, tone?: "info" | "ok" | "warn" | "error") => void;

export function Devices({ state, notify }: { state: State; notify: Notify }) {
  const { trusted, nearby } = state.devices;
  const [joinTarget, setJoinTarget] = useState<NearbyDevice | null>(null);

  return (
    <div className="devices">
      <section>
        <h2>Paired devices</h2>
        {trusted.length === 0 ? (
          <p className="empty">No paired devices yet. Show a pairing code on one computer and enter it on the other.</p>
        ) : (
          <ul className="device-list">
            {trusted.map((d) => (
              <li key={d.device_id} className="device">
                <span className={`dot ${d.online ? "dot--on" : ""}`} aria-label={d.online ? "Online" : "Offline"} />
                <div className="device__main">
                  <p className="device__name">{d.name}</p>
                  <p className="device__sub">
                    {d.online ? "Online" : "Offline"} {d.host ? `at ${d.host}` : ""}. Safety number {d.safety_number}
                  </p>
                </div>
                <div className="device__actions">
                  <button
                    className="btn btn--small"
                    disabled={!d.online}
                    onClick={() =>
                      api
                        .sendTo(d.device_id)
                        .then((r) => r.reached?.length && notify(`Sent your clipboard to ${d.name}.`, "ok"))
                        .catch((e: Error) => notify(e.message, "error"))
                    }
                  >
                    Send clipboard
                  </button>
                  <button
                    className="btn btn--small btn--quiet"
                    onClick={() => {
                      if (confirm(`Unpair ${d.name}? You'll need to pair again to share with it.`))
                        api.unpair(d.device_id).catch((e: Error) => notify(e.message, "error"));
                    }}
                  >
                    Unpair
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      {nearby.length > 0 && (
        <section>
          <h2>Nearby, not paired</h2>
          <ul className="device-list">
            {nearby.map((d) => (
              <li key={d.device_id} className="device">
                <span className="dot dot--nearby" aria-hidden />
                <div className="device__main">
                  <p className="device__name">{d.name}</p>
                  <p className="device__sub">{d.platform} at {d.host}</p>
                </div>
                <button className="btn btn--small" onClick={() => setJoinTarget(d)}>
                  Pair
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="pairing">
        <h2>Add a device</h2>
        <div className="pairing__grid">
          <ShowCode state={state} notify={notify} />
          <JoinForm state={state} notify={notify} target={joinTarget} clearTarget={() => setJoinTarget(null)} />
        </div>
      </section>
    </div>
  );
}

function ShowCode({ state, notify }: { state: State; notify: Notify }) {
  const p = state.pairing;
  const [left, setLeft] = useState(0);
  useEffect(() => {
    if (!p) return;
    const tick = () => setLeft(Math.max(0, Math.round(p.expires_at - Date.now() / 1000)));
    tick();
    const id = window.setInterval(tick, 1000);
    return () => window.clearInterval(id);
  }, [p]);

  if (!p)
    return (
      <div className="pair-box">
        <h3>On this computer</h3>
        <p>Show a one-time code and QR code that the other computer can enter or scan.</p>
        <button className="btn btn--primary" onClick={() => api.openPairing().catch((e: Error) => notify(e.message, "error"))}>
          Show pairing code
        </button>
      </div>
    );
  return (
    <div className="pair-box pair-box--open">
      <h3>Enter this on the other computer</h3>
      <p className="code" aria-label={`Pairing code ${p.code.split("").join(" ")}`}>{p.code}</p>
      <p className="pair-box__addr">
        Address {state.device.ip}, port {state.device.peer_port}
      </p>
      <img className="qr" src={`/api/pair/qr.png?c=${p.code}`} alt="Pairing QR code" width={176} height={176} />
      <p className="pair-box__sub">Expires in {Math.floor(left / 60)}:{String(left % 60).padStart(2, "0")}</p>
      <button className="btn btn--small" onClick={() => api.closePairing()}>
        Stop pairing
      </button>
    </div>
  );
}

function JoinForm({ state, notify, target, clearTarget }: { state: State; notify: Notify; target: NearbyDevice | null; clearTarget: () => void }) {
  const [host, setHost] = useState("");
  const [port, setPort] = useState(String(state.device.peer_port));
  const [code, setCode] = useState("");
  const [link, setLink] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (target) {
      setHost(target.host);
      setPort(String(target.port));
    }
  }, [target]);

  const done = (r: { name: string; safety_number: string }) => {
    notify(`Paired with ${r.name}. Check that both screens show safety number ${r.safety_number}.`, "ok");
    setCode("");
    setLink("");
    clearTarget();
  };
  const go = (fn: () => Promise<{ name: string; safety_number: string }>) => async () => {
    setBusy(true);
    try {
      done(await fn());
    } catch (e) {
      notify((e as Error).message, "error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="pair-box">
      <h3>{target ? `Pair with ${target.name}` : "Join another computer"}</h3>
      <form
        className="form"
        onSubmit={(e) => {
          e.preventDefault();
          go(() => api.join({ host, port: Number(port), code }))();
        }}
      >
        <label>
          Address
          <input value={host} onChange={(e) => setHost(e.target.value)} placeholder="192.168.1.20" required autoComplete="off" />
        </label>
        <label className="form__port">
          Port
          <input value={port} onChange={(e) => setPort(e.target.value)} inputMode="numeric" required />
        </label>
        <label className="form__wide">
          Pairing code
          <input value={code} onChange={(e) => setCode(e.target.value.toUpperCase())} placeholder="K7Q2-9XMP" required autoComplete="off" spellCheck={false} />
        </label>
        <button className="btn btn--primary" disabled={busy}>
          {busy ? "Pairing…" : "Pair"}
        </button>
      </form>
      <details className="alt">
        <summary>Other ways to pair</summary>
        <div className="alt__body">
          <button className="btn btn--small" disabled={busy || !state.camera.running} onClick={go(api.scan)}>
            Scan QR code with camera
          </button>
          {!state.camera.running && <p className="pair-box__sub">Turn the camera on to scan a QR code.</p>}
          <form
            className="link-form"
            onSubmit={(e) => {
              e.preventDefault();
              go(() => api.join({ uri: link.trim() }))();
            }}
          >
            <label>
              Pairing link
              <input value={link} onChange={(e) => setLink(e.target.value)} placeholder="aircopy://pair?…" />
            </label>
            <button className="btn btn--small" disabled={busy || !link}>
              Pair with link
            </button>
          </form>
        </div>
      </details>
    </div>
  );
}
