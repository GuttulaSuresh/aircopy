import { useState } from "react";
import { api, EDGES, type Edge, type State } from "../lib/api";
import { Toggle, useSettings } from "./Settings";

const EDGE_NAME: Record<Edge, string> = { left: "Left", right: "Right", top: "Top", bottom: "Bottom" };
const ARROW: Record<Edge, string> = { left: "←", right: "→", top: "↑", bottom: "↓" };

export function ScreenEdges({ state, notify }: { state: State; notify: (t: string, tone?: "info" | "ok" | "warn" | "error") => void }) {
  const onError = (m: string) => notify(m, "error");
  const [s, set] = useSettings(state.settings, onError);
  const [dragging, setDragging] = useState<string | null>(null);
  const [over, setOver] = useState<Edge | null>(null);
  const trusted = state.devices.trusted;
  const layout = s.edge.layout;
  const isMac = state.device.platform === "Darwin";
  const combo = (e: Edge) => `${isMac ? "⌘⌥" : "Ctrl+Alt+"}${ARROW[e]}`;
  const status = state.capabilities.edge;

  const place = (edge: Edge, deviceId: string) => {
    const next = { ...layout };
    for (const e of EDGES) if (next[e] === deviceId && deviceId) next[e] = ""; // a device sits on one side only
    next[edge] = deviceId;
    set("edge", "layout", next);
  };
  const nameOf = (id: string) => trusted.find((d) => d.device_id === id)?.name;

  const slot = (edge: Edge) => {
    const id = layout[edge];
    const dev = trusted.find((d) => d.device_id === id);
    return (
      <div
        key={edge}
        className={`slot slot--${edge} ${dev ? "slot--filled" : ""} ${over === edge ? "slot--over" : ""}`}
        onDragOver={(e) => {
          if (dragging) {
            e.preventDefault();
            setOver(edge);
          }
        }}
        onDragLeave={() => setOver(null)}
        onDrop={(e) => {
          e.preventDefault();
          setOver(null);
          if (dragging) place(edge, dragging);
          setDragging(null);
        }}
      >
        <label className="slot__label">
          {EDGE_NAME[edge]} edge
          <select value={id} onChange={(e) => place(edge, e.target.value)} aria-label={`Device at the ${edge} edge`}>
            <option value="">Nothing</option>
            {trusted.map((d) => (
              <option key={d.device_id} value={d.device_id}>
                {d.name}
              </option>
            ))}
          </select>
        </label>
        {dev && (
          <div className="slot__dev">
            <span className={`dot ${dev.online ? "dot--on" : ""}`} aria-label={dev.online ? "Online" : "Offline"} />
            <span className="slot__name">{dev.name}</span>
            <button
              className="btn btn--small"
              disabled={!dev.online}
              onClick={() => api.sendEdge(edge).catch((err: Error) => onError(err.message))}
              title={`Send your clipboard to ${dev.name} (${combo(edge)})`}
            >
              Send clipboard {ARROW[edge]}
            </button>
          </div>
        )}
      </div>
    );
  };

  const placedSomewhere = EDGES.some((e) => nameOf(layout[e]));

  return (
    <div className="edges">
      <section>
        <h2>Where your other laptops sit</h2>
        <p className="note">
          Drag a device to the side of this screen where it really sits. Then drag files, folders, text or images to that edge to send them there.
        </p>
        {trusted.length === 0 ? (
          <p className="empty">Pair a device first under Devices, then place it here.</p>
        ) : (
          <>
            <div className="chips" aria-label="Paired devices">
              {trusted.map((d) => (
                <span
                  key={d.device_id}
                  className="chip"
                  draggable
                  onDragStart={(e) => {
                    setDragging(d.device_id);
                    e.dataTransfer.setData("text/plain", d.name);
                  }}
                  onDragEnd={() => setDragging(null)}
                >
                  <span className={`dot ${d.online ? "dot--on" : ""}`} aria-hidden />
                  {d.name}
                </span>
              ))}
            </div>
            <div className="arrange">
              {slot("top")}
              {slot("left")}
              <div className="arrange__me" aria-label="This laptop">
                <span className="arrange__me-name">{state.device.name}</span>
                <span className="arrange__me-sub">This laptop</span>
              </div>
              {slot("right")}
              {slot("bottom")}
            </div>
          </>
        )}
      </section>

      <section>
        <h2>Sending</h2>
        <Toggle
          label="Send by dragging to a screen edge"
          hint="A drop panel appears at the edge only while you drag something there. Clicks and normal mouse movement never send anything."
          checked={s.edge.enabled}
          onChange={(v) => set("edge", "enabled", v)}
        />
        <Toggle
          label="Keyboard shortcuts"
          hint={`${combo("right")} sends your clipboard to the device on the right; the other arrows work the same way. Takes effect after restarting AirCopy.`}
          checked={s.edge.hotkeys}
          onChange={(v) => set("edge", "hotkeys", v)}
        />
        <Toggle
          label="Share my clipboard automatically"
          hint="Every new copy of text or an image goes to your online paired devices that also have this on. Passwords, keys and files are never shared automatically."
          checked={s.edge.clipboard_sync}
          onChange={(v) => set("edge", "clipboard_sync", v)}
        />
        {!placedSomewhere && trusted.length > 0 && <p className="note">Place at least one device above to start sending.</p>}
      </section>

      <section>
        <h2>On this computer</h2>
        <dl className="caps">
          <dt>Edge detection</dt>
          <dd>{statusWord(status.hooks)}</dd>
          <dt>Drop panel</dt>
          <dd>{statusWord(status.drop_panel)}</dd>
          <dt>Shortcuts</dt>
          <dd>{s.edge.hotkeys ? statusWord(status.shortcuts) : "Off"}</dd>
        </dl>
        {status.notes?.map((n) => (
          <p key={n} className="note">
            {n}
          </p>
        ))}
      </section>
    </div>
  );
}

function statusWord(v?: string) {
  if (!v || v === "off") return "Off";
  if (v === "on") return "Working";
  if (v === "starting") return "Starting…";
  if (v === "needs permission") return "Needs permission (see below)";
  return v.charAt(0).toUpperCase() + v.slice(1);
}
