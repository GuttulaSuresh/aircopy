"""Locate or download the MediaPipe HandLandmarker model (~7.5 MB, one time)."""
from __future__ import annotations

import shutil
import urllib.request
from pathlib import Path

MODEL_URL = "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/latest/hand_landmarker.task"
MODEL_NAME = "hand_landmarker.task"


def model_path(data_dir: Path) -> Path:
    return Path(data_dir) / "models" / MODEL_NAME


def find_model(data_dir: Path) -> Path | None:
    candidates = [model_path(data_dir), Path(__file__).resolve().parent.parent / "models" / MODEL_NAME]
    for c in candidates:
        if c.exists() and c.stat().st_size > 1_000_000:
            return c
    return None


def ensure_model(data_dir: Path, quiet: bool = False) -> Path:
    found = find_model(data_dir)
    if found:
        return found
    dest = model_path(data_dir)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".part")
    if not quiet:
        print(f"Downloading hand-tracking model to {dest} ...")
    with urllib.request.urlopen(MODEL_URL, timeout=60) as resp, open(tmp, "wb") as fh:
        shutil.copyfileobj(resp, fh)
    if tmp.stat().st_size < 1_000_000:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(
            "Model download looks incomplete. Download it manually from\n"
            f"  {MODEL_URL}\nand save it as {dest}"
        )
    tmp.replace(dest)
    return dest
