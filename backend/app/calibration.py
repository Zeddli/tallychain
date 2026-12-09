"""calibration.json: the table setup that cannot be detected automatically.

Kept in the repo root (git-ignored) or at $TALLY_CALIBRATION. Sections:
- "racks":   [{"id": "RACK-A", "x", "y", "w", "h"} in cm] from /setup
- "rackcam": {"RACK-A": {"lines": [{"y", "x0", "x1"}, ...]}} shelf lines in
             rack-camera pixels, level 1 = bottom line
- "vision":  {"px_per_cm": float} last good scale of the overhead camera
"""

import json
import os
import threading

_LOCK = threading.Lock()
_MAX_RACKS = 4


def path() -> str:
    return os.environ.get("TALLY_CALIBRATION", "calibration.json")


def _read() -> dict:
    try:
        with open(path(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(data: dict) -> None:
    tmp = path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path())


# ---- racks ----

def load_racks() -> list[dict]:
    """Calibrated racks as [{"id","x","y","w","h"}], [] when none."""
    racks = _read().get("racks", [])
    return [r for r in racks if isinstance(r, dict) and "id" in r][: _MAX_RACKS]


def save_racks(racks: list[dict]) -> list[dict]:
    """Persist 1-4 racks ({"id","x","y","w","h"} cm); returns the saved list."""
    if not 1 <= len(racks) <= _MAX_RACKS:
        raise ValueError(f"1-{_MAX_RACKS} racks required, got {len(racks)}")
    clean = [
        {
            "id": str(r["id"]),
            "x": float(r["x"]),
            "y": float(r["y"]),
            "w": float(r["w"]),
            "h": float(r["h"]),
        }
        for r in racks
    ]
    with _LOCK:
        data = _read()
        data["racks"] = clean
        _write(data)
    return clean


# ---- rack camera shelf lines ----

def load_rackcam() -> dict:
    """{rack_id: {"lines": [{"y","x0","x1"}, ...]}} in rack-camera pixels."""
    rackcam = _read().get("rackcam", {})
    return rackcam if isinstance(rackcam, dict) else {}


def save_rackcam(rackcam: dict) -> dict:
    with _LOCK:
        data = _read()
        data["rackcam"] = rackcam
        _write(data)
    return rackcam


# ---- vision scale ----

def load_vision() -> dict:
    vision = _read().get("vision", {})
    return vision if isinstance(vision, dict) else {}


def save_vision(patch: dict) -> dict:
    with _LOCK:
        data = _read()
        vision = data.get("vision", {})
        vision.update(patch)
        data["vision"] = vision
        _write(data)
    return vision
