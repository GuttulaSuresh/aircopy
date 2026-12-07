import { useEffect, useState } from "react";
import { api, formatBytes, KIND_LABEL, type State } from "../lib/api";

type Mode = "empty" | "holding" | "incoming" | "confirm";

export function HandPanel({ state, onError }: { state: State; onError: (m: string) => void }) {
  const { holding, incoming, pending_confirm } = state.transfer;
  const mode: Mode = pending_confirm ? "confirm" : holding ? "holding" : incoming ? "incoming" : "empty";
  const ttl = state.settings.transfer.offer_ttl_s;
  const expiresIn = holding?.expires_in ?? incoming?.expires_in ?? 0;
  const remaining = useCountdown(expiresIn, state.time);
  const online = state.devices.trusted.filter((d) => d.online).length;

  const run = (fn: () => Promise<unknown>) => () => fn().catch((e: Error) => onError(e.message));

  const meta = pending_confirm?.meta ?? holding?.meta ?? incoming?.meta;
  const cameraOn = state.camera.running;
  const edgeMode = !cameraOn && mode === "empty";
  const placed = (["right", "left", "top", "bottom"] as const)
    .map((e) => ({ edge: e, dev: state.devices.trusted.find((d) => d.device_id === state.settings.edge.layout[e]) }))
    .filter((p) => p.dev);
  const headline = edgeMode ? "Ready" : { empty: "Empty", holding: "Holding", incoming: "Ready to drop", confirm: "Confirm first" }[mode];

  return (
    <section className={`hand hand--${mode}`} aria-live="polite" aria-label="Your hand">
      <p className="hand__caption">{edgeMode ? "This laptop" : "Your hand"}</p>
      <h1 key={mode} className="hand__state">
        {headline}
      </h1>

      {meta && (
        <div className="hand__item">
          <p className="hand__summary">{meta.summary === "(hidden)" || meta.summary === "(sensitive)" ? "Contents hidden for privacy" : meta.summary || KIND_LABEL[meta.kind]}</p>
          <p className="hand__meta">
            {KIND_LABEL[meta.kind] ?? meta.kind}, {formatBytes(meta.size)}
            {mode === "incoming" && incoming ? `, from ${incoming.source}` : ""}
          </p>
        </div>
      )}

      {(mode === "holding" || mode === "incoming") && (
        <div className="hand__timer" role="timer" aria-label={`${Math.ceil(remaining)} seconds left`}>
          <div className="hand__bar" style={{ width: `${Math.max(0, Math.min(100, (remaining / ttl) * 100))}%` }} />
          <span>{Math.ceil(remaining)} s left</span>
        </div>
      )}

      <p className="hand__hint">
        {edgeMode &&
          (placed.length
            ? `Drag files, folders or text to the ${placed[0].edge} edge to send them to ${placed[0].dev!.name}${placed.length > 1 ? `, or to the ${placed[1].edge} edge for ${placed[1].dev!.name}` : ""}.`
            : state.devices.trusted.length
              ? "Open Screen edges and place your paired devices around this laptop to start sending."
              : "Pair a second computer below to start sending.")}
        {mode === "empty" && !edgeMode &&
          (online
            ? "Select something, then pinch in front of the camera to grab it."
            : "Pair a second computer below, then pinch to grab whatever you have selected.")}
        {mode === "holding" && "Move your closed hand to the other computer's camera and open it there. Open it here to put it back."}
        {mode === "incoming" && "Show this camera your closed hand, then open it to drop the content into the app you're using."}
        {mode === "confirm" &&
          `This looks like a ${pending_confirm!.kinds.join(" and ")}. It will only be sent, encrypted, to your paired devices.`}
      </p>

      <div className="hand__actions">
        {edgeMode &&
          placed.map((p) => (
            <button key={p.edge} className="btn btn--primary" disabled={!p.dev!.online} onClick={run(() => api.sendEdge(p.edge))}>
              Send clipboard to {p.dev!.name}
            </button>
          ))}
        {mode === "empty" && (
          <button className={edgeMode && placed.length ? "btn" : "btn btn--primary"} onClick={run(api.grab)}>
            Grab clipboard
          </button>
        )}
        {mode === "incoming" && (
          <button className="btn btn--primary" onClick={run(api.drop)}>
            Drop here
          </button>
        )}
        {mode === "confirm" && (
          <>
            <button className="btn btn--primary" onClick={run(() => api.confirm(true))}>
              Send anyway
            </button>
            <button className="btn" onClick={run(() => api.confirm(false))}>
              Don't send
            </button>
          </>
        )}
        {(mode === "holding" || mode === "incoming") && (
          <button className="btn" onClick={run(api.cancel)}>
            Cancel transfer
          </button>
        )}
      </div>
    </section>
  );
}

function useCountdown(expiresIn: number, stamp: number) {
  const [left, setLeft] = useState(expiresIn);
  useEffect(() => {
    const start = performance.now();
    setLeft(expiresIn);
    if (expiresIn <= 0) return;
    const id = window.setInterval(() => setLeft(Math.max(0, expiresIn - (performance.now() - start) / 1000)), 200);
    return () => window.clearInterval(id);
  }, [expiresIn, stamp]);
  return left;
}
