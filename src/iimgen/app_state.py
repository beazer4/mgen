"""Run management for the interactive app: list, create, load runs with stems and lock."""

import json
import re
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .midi_utils import MIDITrack, read_midi, write_midi, tempo_from_run_plan
from .plan import GlobalPlan


RUNS_DIR = Path("runs")


def _ensure_runs_dir() -> Path:
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    return RUNS_DIR


def sanitize_run_folder_name(name: str) -> str:
    """Turn a user-facing song title into a safe single path segment."""
    n = (name or "").strip()
    if not n:
        return ""
    n = re.sub(r"[^\w\-.]+", "_", n, flags=re.UNICODE)
    n = re.sub(r"_+", "_", n).strip("._-")
    return (n[:80] or "song")


def create_run_id(song_name: Optional[str] = None) -> str:
    """
    Return a new run id (folder name under runs/).

    If song_name is non-empty after strip, use a sanitized form; if that folder
    already exists, append a short unique suffix.
    Otherwise use timestamp_uuid.
    """
    base = sanitize_run_folder_name(song_name) if song_name else ""
    root = _ensure_runs_dir()
    if base:
        if not (root / base).exists():
            return base
        return f"{base}_{uuid.uuid4().hex[:8]}"
    return f"{int(time.time())}_{uuid.uuid4().hex[:8]}"


def get_run_path(run_id: str) -> Path:
    """Return the directory path for a run."""
    return _ensure_runs_dir() / run_id


def list_runs() -> List[str]:
    """List run ids, newest first (by folder mtime)."""
    if not RUNS_DIR.exists():
        return []
    dirs = [d for d in RUNS_DIR.iterdir() if d.is_dir()]
    dirs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return [d.name for d in dirs]


def run_exists(run_id: str) -> bool:
    """Check if a run directory exists and has plan.json."""
    p = get_run_path(run_id)
    return (p / "plan.json").exists()


def save_run(
    run_id: str,
    plan: GlobalPlan,
    tracks: List[MIDITrack],
    lock: Dict[str, Any],
    config_dict: Optional[Dict[str, Any]] = None,
) -> Path:
    """
    Save plan, stems, combined MIDI, and lock to runs/<run_id>/.
    tracks must be in order: harmony, drums, bass, melody (or subset by enabled).
    """
    root = get_run_path(run_id)
    root.mkdir(parents=True, exist_ok=True)
    stems_dir = root / "stems"
    stems_dir.mkdir(exist_ok=True)

    # Save plan
    with open(root / "plan.json", "w") as f:
        json.dump(plan.to_dict(), f, indent=2)

    # Save each track as stem and build name->track for lock
    track_names: List[str] = []
    for track in tracks:
        name = track.name.lower()
        track_names.append(name)
        write_midi([track], plan.tempo, stems_dir / f"{name}.mid")

    # Combined song.mid
    write_midi(tracks, plan.tempo, root / "song.mid")

    # Lock: seeds, config snapshot, directives, style_controls
    if config_dict is not None:
        lock["config_snapshot"] = config_dict
    lock["stems"] = track_names
    with open(root / "lock.json", "w") as f:
        json.dump(lock, f, indent=2)

    return root


def load_plan(run_id: str) -> GlobalPlan:
    """Load plan from runs/<run_id>/plan.json."""
    path = get_run_path(run_id) / "plan.json"
    if not path.exists():
        raise FileNotFoundError(f"No plan.json at {path}")
    with open(path) as f:
        return GlobalPlan.from_dict(json.load(f))


def load_lock(run_id: str) -> Dict[str, Any]:
    """Load lock from runs/<run_id>/lock.json."""
    path = get_run_path(run_id) / "lock.json"
    if not path.exists():
        return {}
    with open(path) as f:
        return json.load(f)


def load_stems(run_id: str) -> Tuple[Dict[str, MIDITrack], int]:
    """
    Load all stems from runs/<run_id>/stems/*.mid.
    Returns (name -> MIDITrack), tempo.
    Uses tempo from first file; stems should share same tempo.
    """
    stems_dir = get_run_path(run_id) / "stems"
    if not stems_dir.exists():
        raise FileNotFoundError(f"No stems dir at {stems_dir}")
    out: Dict[str, MIDITrack] = {}
    root = get_run_path(run_id)
    tempo = tempo_from_run_plan(root)
    for p in sorted(stems_dir.glob("*.mid")):
        tracks, _ = read_midi(p, tempo_bpm=tempo)
        if tracks:
            name = p.stem.lower()
            out[name] = tracks[0]
    return out, tempo


def load_run(run_id: str) -> Tuple[GlobalPlan, Dict[str, MIDITrack], Dict[str, Any]]:
    """Load plan, stems, and lock for a run."""
    plan = load_plan(run_id)
    stems, _ = load_stems(run_id)
    lock = load_lock(run_id)
    return plan, stems, lock
