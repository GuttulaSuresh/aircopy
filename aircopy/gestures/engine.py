"""Camera loop: webcam -> MediaPipe HandLandmarker -> classifier -> state machine.

Runs in its own thread. All frames are processed locally and never leave the
device; the dashboard's preview stream is served on localhost only and is
encoded only while someone is watching it.
"""
from __future__ import annotations

import logging
import sys
import threading
import time
from pathlib import Path
from typing import Callable

import numpy as np

from ..config import GestureSettings
from .classifier import HAND_CONNECTIONS, classify, palm_center, palm_size
from .state_machine import GestureStateMachine
from .types import Gesture, GestureEvent, HandObservation

log = logging.getLogger("aircopy.gestures")

_COLORS = {  # BGR
    Gesture.PINCH: (80, 200, 255),
    Gesture.FIST: (80, 160, 255),
    Gesture.OPEN_PALM: (120, 220, 120),
    Gesture.NONE: (200, 200, 200),
}


class GestureEngine:
    def __init__(
        self,
        settings: GestureSettings,
        model_file: Path | None,
        on_event: Callable[[GestureEvent], None],
        on_status: Callable[[dict], None] | None = None,
    ):
        self.settings = settings
        self.model_file = model_file
        self.on_event = on_event
        self.on_status = on_status or (lambda s: None)
        self.sm = GestureStateMachine(settings, mirror=settings.mirror_preview)
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._frame_lock = threading.Lock()
        self._latest_bgr: np.ndarray | None = None
        self._latest_jpeg: bytes | None = None
        self.preview_clients = 0
        self.status: dict = {"running": False, "error": None, "fps": 0.0, "hand": False, "gesture": "none", "confidence": 0.0}
        self.overlay_text: str = ""

    # ---- lifecycle -----------------------------------------------------
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="aircopy-camera", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)
        self._set_status(running=False, hand=False)

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def _set_status(self, **kw) -> None:
        self.status.update(kw)
        try:
            self.on_status(dict(self.status))
        except Exception:  # pragma: no cover - UI callback must never kill the loop
            log.exception("status callback failed")

    # ---- preview / QR --------------------------------------------------
    def latest_jpeg(self) -> bytes | None:
        with self._frame_lock:
            return self._latest_jpeg

    def scan_qr(self, timeout_s: float = 8.0) -> str | None:
        """Look for an aircopy:// QR code in the live camera feed."""
        import cv2

        detector = cv2.QRCodeDetector()
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            with self._frame_lock:
                frame = None if self._latest_bgr is None else self._latest_bgr.copy()
            if frame is not None:
                text, _pts, _ = detector.detectAndDecode(frame)
                if text and text.startswith("aircopy://"):
                    return text
            time.sleep(0.1)
        return None

    # ---- main loop -----------------------------------------------------
    def _open_landmarker(self):
        import mediapipe as mp
        from mediapipe.tasks import python as mp_python
        from mediapipe.tasks.python import vision

        if not self.model_file or not Path(self.model_file).exists():
            raise RuntimeError("Hand model not found. Run `aircopy setup` to download it.")
        opts = vision.HandLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=str(self.model_file)),
            running_mode=vision.RunningMode.VIDEO,
            num_hands=1,
            min_hand_detection_confidence=self.settings.detection_confidence,
            min_hand_presence_confidence=self.settings.detection_confidence,
            min_tracking_confidence=0.5,
        )
        return mp, vision.HandLandmarker.create_from_options(opts)

    def _open_camera(self):
        import cv2

        idx = self.settings.camera_index
        # DirectShow opens much faster than MSMF on Windows
        backend = cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY
        cap = cv2.VideoCapture(idx, backend)
        if not cap.isOpened():
            raise RuntimeError(
                f"Could not open camera {idx}. Check that no other app is using it and that camera "
                "permission is granted (macOS: System Settings > Privacy & Security > Camera)."
            )
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.settings.camera_width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.settings.camera_height)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)  # always process the newest frame (latency)
        return cap

    def _run(self) -> None:
        import cv2

        try:
            mp, landmarker = self._open_landmarker()
            cap = self._open_camera()
        except Exception as exc:
            log.error("camera engine failed to start: %s", exc)
            self._set_status(running=False, error=str(exc))
            return

        self._set_status(running=True, error=None)
        t_start = time.monotonic()
        frames, fps_t0, last_status = 0, time.monotonic(), 0.0
        last_ts_ms = -1
        try:
            while not self._stop.is_set():
                ok, frame = cap.read()
                if not ok:
                    time.sleep(0.02)
                    continue
                h, w = frame.shape[:2]
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                ts_ms = int((time.monotonic() - t_start) * 1000)
                if ts_ms <= last_ts_ms:
                    ts_ms = last_ts_ms + 1  # MediaPipe VIDEO mode needs strictly increasing timestamps
                last_ts_ms = ts_ms
                result = landmarker.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ts_ms)

                obs = self._observe(result, w, h)
                for ev in self.sm.update(obs):
                    try:
                        self.on_event(ev)
                    except Exception:
                        log.exception("gesture handler failed")

                with self._frame_lock:
                    self._latest_bgr = frame
                if self.preview_clients > 0:
                    jpeg = self._render_preview(frame, obs)
                    with self._frame_lock:
                        self._latest_jpeg = jpeg

                frames += 1
                now = time.monotonic()
                if now - fps_t0 >= 1.0:
                    self.status["fps"] = round(frames / (now - fps_t0), 1)
                    frames, fps_t0 = 0, now
                if now - last_status > 0.2:
                    last_status = now
                    self._set_status(hand=obs.hand_present, gesture=self.sm.held.value, confidence=round(obs.confidence, 2))
        finally:
            cap.release()
            landmarker.close()
            self._set_status(running=False, hand=False)

    def _observe(self, result, w: int, h: int) -> HandObservation:
        if not result.hand_landmarks:
            return HandObservation(hand_present=False)
        pts = np.array([[p.x * w, p.y * h, p.z * w] for p in result.hand_landmarks[0]], dtype=float)
        g, conf, metrics = classify(pts, self.settings.pinch_threshold)
        return HandObservation(
            hand_present=True,
            gesture=g,
            confidence=conf,
            landmarks=pts,
            palm_center=palm_center(pts),
            palm_size=palm_size(pts),
            metrics=metrics,
        )

    def _render_preview(self, frame: np.ndarray, obs: HandObservation) -> bytes:
        import cv2

        img = frame.copy()
        if obs.landmarks is not None:
            color = _COLORS.get(obs.gesture, (200, 200, 200))
            pts = obs.landmarks[:, :2].astype(int)
            for a, b in HAND_CONNECTIONS:
                cv2.line(img, tuple(pts[a]), tuple(pts[b]), color, 2, cv2.LINE_AA)
            for p in pts:
                cv2.circle(img, tuple(p), 3, (255, 255, 255), -1, cv2.LINE_AA)
        if self.settings.mirror_preview:
            img = cv2.flip(img, 1)
        label = f"{obs.gesture.value}  {obs.confidence:.2f}" if obs.hand_present else "no hand"
        cv2.rectangle(img, (0, 0), (img.shape[1], 30), (20, 20, 20), -1)
        cv2.putText(img, label, (10, 21), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1, cv2.LINE_AA)
        if self.overlay_text:
            cv2.putText(img, self.overlay_text[:60], (10, img.shape[0] - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (80, 220, 255), 1, cv2.LINE_AA)
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 70])
        return buf.tobytes() if ok else b""
