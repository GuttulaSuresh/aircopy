import { useEffect, useRef, useState } from "react";
import { api, type Settings, type State } from "../lib/api";

type Section = keyof Pick<Settings, "gestures" | "transfer" | "privacy" | "edge">;

/** Local draft of settings that saves itself (debounced) as the user edits. */
export function useSettings(initial: Settings, onError: (m: string) => void) {
  const [draft, setDraft] = useState(initial);
  const timer = useRef<number>();
  const pending = useRef<Record<string, Record<string, unknown>>>({});
  useEffect(() => setDraft(initial), [initial]);

  const set = <S extends Section, K extends keyof Settings[S]>(section: S, key: K, value: Settings[S][K]) => {
    setDraft((d) => ({ ...d, [section]: { ...d[section], [key]: value } }));
    pending.current[section] = { ...(pending.current[section] ?? {}), [key as string]: value };
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      const patch = pending.current;
      pending.current = {};
      api.patchSettings(patch).catch((e: Error) => onError(e.message));
    }, 350);
  };
  return [draft, set] as const;
}

const GESTURES: [string, string, string][] = [
  ["pinch", "Pinch", "Thumb and index fingertips together"],
  ["fist", "Fist", "All fingers curled"],
  ["open_palm", "Open hand", "All fingers spread"],
  ["swipe_left", "Swipe left", "Quick sideways move of the hand"],
  ["swipe_right", "Swipe right", "Quick sideways move of the hand"],
];
const ACTIONS: [string, string][] = [
  ["copy", "Grab content"],
  ["paste", "Drop content"],
  ["cancel", "Cancel transfer"],
  ["none", "Do nothing"],
];

export function GestureSettings({ state, onError }: { state: State; onError: (m: string) => void }) {
  const [s, set] = useSettings(state.settings, onError);
  const g = s.gestures;
  const bind = (gesture: string, action: string) => set("gestures", "bindings", { ...g.bindings, [gesture]: action });
  return (
    <div className="settings">
      <section>
        <h2>What each gesture does</h2>
        <table className="bindings">
          <tbody>
            {GESTURES.map(([id, name, desc]) => (
              <tr key={id}>
                <th scope="row">
                  {name}
                  <span>{desc}</span>
                </th>
                <td>
                  <select aria-label={`Action for ${name}`} value={g.bindings[id] ?? "none"} onChange={(e) => bind(id, e.target.value)}>
                    {ACTIONS.map(([v, l]) => (
                      <option key={v} value={v}>
                        {l}
                      </option>
                    ))}
                  </select>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section>
        <h2>Accuracy</h2>
        <Toggle
          label="Drop only after a closed hand"
          hint="An open hand pastes only if this camera saw your pinch or fist a moment before, so waving never pastes by accident."
          checked={g.release_requires_closed_first}
          onChange={(v) => set("gestures", "release_requires_closed_first", v)}
        />
        <Range label="Pinch sensitivity" hint="Higher accepts looser pinches." min={0.15} max={0.6} step={0.01} value={g.pinch_threshold} onChange={(v) => set("gestures", "pinch_threshold", v)} />
        <Range label="Minimum confidence" min={0.3} max={0.95} step={0.05} value={g.min_confidence} onChange={(v) => set("gestures", "min_confidence", v)} />
        <Range label="Steady frames before a gesture counts" hint="More frames means fewer accidental triggers but a slower response." min={2} max={12} step={1} value={g.stable_frames} onChange={(v) => set("gestures", "stable_frames", v)} />
        <Range label="Seconds between repeated gestures" min={0.3} max={4} step={0.1} value={g.cooldown_s} onChange={(v) => set("gestures", "cooldown_s", v)} />
        <Range label="Swipe speed" hint="Palm widths per second." min={0.8} max={4} step={0.1} value={g.swipe_min_speed} onChange={(v) => set("gestures", "swipe_min_speed", v)} />
      </section>

      <section>
        <h2>Camera</h2>
        <Toggle label="Mirror the preview" checked={g.mirror_preview} onChange={(v) => set("gestures", "mirror_preview", v)} />
        <label className="field">
          Camera number
          <input type="number" min={0} max={9} value={g.camera_index} onChange={(e) => set("gestures", "camera_index", Number(e.target.value))} />
          <span className="field__hint">Takes effect after turning the camera off and on.</span>
        </label>
      </section>
    </div>
  );
}

export function PrivacySettings({ state, onError }: { state: State; onError: (m: string) => void }) {
  const [s, set] = useSettings(state.settings, onError);
  const p = s.privacy;
  const t = s.transfer;
  const caps = state.capabilities;
  return (
    <div className="settings">
      <section>
        <h2>Privacy</h2>
        <Toggle label="Ask before sending passwords, keys and card numbers" checked={p.confirm_sensitive} onChange={(v) => set("privacy", "confirm_sensitive", v)} />
        <Toggle label="Keep a transfer history" hint="In memory only, never on disk." checked={p.keep_history} onChange={(v) => set("privacy", "keep_history", v)} />
        <Toggle label="Show content previews in history" checked={p.history_store_previews} onChange={(v) => set("privacy", "history_store_previews", v)} />
        <Range label="Erase history after (minutes)" min={1} max={120} step={1} value={Math.round(p.history_ttl_s / 60)} onChange={(v) => set("privacy", "history_ttl_s", v * 60)} />
        <Toggle label="Show the floating status bar" hint="Takes effect on restart." checked={p.show_overlay} onChange={(v) => set("privacy", "show_overlay", v)} />
      </section>

      <section>
        <h2>Transfers</h2>
        <Toggle
          label="Copy the current selection when grabbing"
          hint="Presses Ctrl+C (⌘C on Mac) for you, so you only need to select."
          checked={t.auto_copy_selection}
          disabled={!caps.keystrokes}
          onChange={(v) => set("transfer", "auto_copy_selection", v)}
        />
        <Toggle
          label="Paste automatically when dropping"
          hint="Presses Ctrl+V (⌘V) in the app you're using. When off, content lands on the clipboard."
          checked={t.auto_paste}
          disabled={!caps.keystrokes}
          onChange={(v) => set("transfer", "auto_paste", v)}
        />
        <Range label="Seconds to drop before a grab expires" min={10} max={180} step={5} value={t.offer_ttl_s} onChange={(v) => set("transfer", "offer_ttl_s", v)} />
        <Range label="Largest transfer (MB)" min={10} max={4096} step={10} value={t.max_transfer_mb} onChange={(v) => set("transfer", "max_transfer_mb", v)} />
        <label className="field">
          Save received files in
          <input value={t.receive_dir} onChange={(e) => set("transfer", "receive_dir", e.target.value)} spellCheck={false} />
        </label>
      </section>

      <section>
        <h2>What works on this computer</h2>
        <dl className="caps">
          <dt>Clipboard</dt>
          <dd>
            {caps.clipboard_formats.map(formatName).join(", ")} through {caps.clipboard_backend}
          </dd>
          <dt>Automatic copy and paste</dt>
          <dd>{caps.keystrokes ? "Available" : `Not available. ${caps.keystrokes_note}`}</dd>
          <dt>Finding nearby devices</dt>
          <dd>{caps.discovery_error ? `Off (${caps.discovery_error}). Pair by address instead.` : "On, using your local network"}</dd>
          <dt>Relay for other networks</dt>
          <dd>{caps.relay ? `${caps.relay.url}, ${caps.relay.connected ? "connected" : "connecting"}` : "Not configured"}</dd>
          <dt>This computer's key</dt>
          <dd className="tabular">{state.device.fingerprint}</dd>
        </dl>
        {state.device.platform === "Darwin" && !caps.keystrokes && (
          <p className="note">On macOS, allow your terminal or AirCopy under System Settings, Privacy &amp; Security, Accessibility.</p>
        )}
      </section>
    </div>
  );
}

function formatName(f: string) {
  return { text: "text", rich_text: "formatted text", image: "images", files: "files and folders" }[f] ?? f;
}

export function Toggle({ label, hint, checked, onChange, disabled }: { label: string; hint?: string; checked: boolean; onChange: (v: boolean) => void; disabled?: boolean }) {
  return (
    <label className={`toggle ${disabled ? "toggle--disabled" : ""}`}>
      <input type="checkbox" role="switch" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
      <span className="toggle__track" aria-hidden />
      <span className="toggle__text">
        {label}
        {hint && <span className="field__hint">{hint}</span>}
      </span>
    </label>
  );
}

export function Range({ label, hint, min, max, step, value, onChange }: { label: string; hint?: string; min: number; max: number; step: number; value: number; onChange: (v: number) => void }) {
  return (
    <label className="field field--range">
      <span className="field__row">
        {label}
        <output>{Number.isInteger(step) ? value : value.toFixed(2)}</output>
      </span>
      <input type="range" min={min} max={max} step={step} value={value} onChange={(e) => onChange(Number(e.target.value))} />
      {hint && <span className="field__hint">{hint}</span>}
    </label>
  );
}
