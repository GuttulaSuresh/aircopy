import { useState } from "react";
import { api, type CameraStatus, type State } from "../lib/api";

const GESTURE_NAME: Record<string, string> = {
  none: "No gesture",
  pinch: "Pinch",
  fist: "Fist",
  open_palm: "Open hand",
  swipe_left: "Swipe left",
  swipe_right: "Swipe right",
};

export function CameraPanel({ state, camera, lastGesture, onError }: { state: State; camera: CameraStatus; lastGesture: string | null; onError: (m: string) => void }) {
  const enabled = state.settings.privacy.camera_enabled && state.capabilities.camera_available;
  const toggle = () => api.camera(!state.settings.privacy.camera_enabled).catch((e: Error) => onError(e.message));

  return (
    <section className={`camera ${camera.running ? "" : "camera--off"}`} aria-label="Camera">
      <div className="camera__frame">
        {camera.running ? (
          <img src={`/api/camera/stream?t=${state.device.device_id}`} alt="Live camera with hand tracking" />
        ) : (
          <div className="camera__off">
            {!state.capabilities.camera_available ? (
              <p>Gestures are off on this computer. Restart AirCopy without <code>--no-camera</code> after running <code>aircopy setup</code>.</p>
            ) : camera.error ? (
              <p>{camera.error}</p>
            ) : enabled ? (
              <p>Starting camera…</p>
            ) : (
              <p>Camera is off. Nothing is being recorded.</p>
            )}
          </div>
        )}
      </div>
      <div className="camera__bar">
        <span className={`dot ${camera.hand ? "dot--on" : ""}`} aria-hidden />
        <span className="camera__readout">
          {camera.running ? (camera.hand ? GESTURE_NAME[camera.gesture ?? "none"] : "No hand in view") : "Camera off"}
          {lastGesture && camera.running ? <span className="camera__last">, last action: {GESTURE_NAME[lastGesture] ?? lastGesture}</span> : null}
        </span>
        {camera.running && camera.fps ? <span className="camera__fps">{camera.fps} fps</span> : null}
        {state.capabilities.camera_available && (
          <button className="btn btn--small" onClick={toggle} aria-pressed={state.settings.privacy.camera_enabled}>
            {state.settings.privacy.camera_enabled ? "Turn camera off" : "Turn camera on"}
          </button>
        )}
      </div>
      <p className="camera__privacy">Frames are analysed on this computer and never sent anywhere.</p>
      {state.dev && <Simulator onError={onError} />}
    </section>
  );
}

function Simulator({ onError }: { onError: (m: string) => void }) {
  const [text, setText] = useState("hello from dry run");
  const [saved, setSaved] = useState(false);
  const fire = (g: string) => () => api.simulate(g).catch((e: Error) => onError(e.message));
  return (
    <div className="sim" aria-label="Gesture simulator">
      <form
        className="sim__clip"
        onSubmit={(e) => {
          e.preventDefault();
          api.setDemoClipboard(text).then(() => setSaved(true)).catch((err: Error) => onError(err.message));
        }}
      >
        <label>
          Demo clipboard
          <input value={text} onChange={(e) => { setText(e.target.value); setSaved(false); }} />
        </label>
        <button className="btn btn--small">{saved ? "Clipboard set" : "Set clipboard"}</button>
      </form>
      <span>Simulate:</span>
      <button className="btn btn--small" onClick={fire("pinch")}>Pinch</button>
      <button className="btn btn--small" onClick={fire("open_palm")}>Open hand</button>
      <button className="btn btn--small" onClick={fire("swipe_left")}>Swipe left</button>
    </div>
  );
}
