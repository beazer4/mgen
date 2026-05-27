from __future__ import annotations

"""
FastAPI backend for web-based song generation.

Run locally from the repo root with:

    uvicorn web_api:app --reload

Then open http://127.0.0.1:8000 in your browser.
"""

import sys
import json
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

REPO_ROOT = Path(__file__).resolve().parent
SRC_DIR = REPO_ROOT / "src"

sys.path.insert(0, str(SRC_DIR))

from iimgen.config import Config  # type: ignore
from iimgen.pipeline import generate_song  # type: ignore
from iimgen.plan import GlobalPlan  # type: ignore
from iimgen.postprocess import postprocess_track  # type: ignore
from iimgen.midi_utils import write_midi, read_midi, MIDITrack  # type: ignore
from iimgen.instruments import drums, bass, melody  # type: ignore


SESSION_SLUG_RE = re.compile(r"[^a-z0-9]+")
WEB_SESSIONS_DIR = REPO_ROOT / "web_sessions"


def _slugify(name: str) -> str:
    n = name.strip().lower()
    n = SESSION_SLUG_RE.sub("-", n).strip("-")
    return n or "untitled"


def _unique_session_slug(slug: str) -> str:
    WEB_SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    if not (WEB_SESSIONS_DIR / slug).exists():
        return slug
    i = 2
    while True:
        candidate = f"{slug}-{i}"
        if not (WEB_SESSIONS_DIR / candidate).exists():
            return candidate
        i += 1


def _session_path(session_id: str) -> Path:
    return WEB_SESSIONS_DIR / session_id


def _session_meta_path(session_id: str) -> Path:
    return _session_path(session_id) / "session.json"


def _load_json(path: Path) -> Dict[str, Any]:
    with open(path) as f:
        return json.load(f)


def _save_json(path: Path, obj: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        json.dump(obj, f, indent=2)


def _next_run_id(session_root: Path) -> str:
    max_n = 0
    for p in session_root.iterdir():
        if p.is_dir() and p.name.startswith("v"):
            suf = p.name[1:]
            if suf.isdigit():
                max_n = max(max_n, int(suf))
    return f"v{max_n + 1}"


def _list_session_runs(session_root: Path) -> List[str]:
    runs: List[Tuple[int, str]] = []
    for p in session_root.iterdir():
        if p.is_dir() and p.name.startswith("v"):
            suf = p.name[1:]
            if suf.isdigit():
                runs.append((int(suf), p.name))
    runs.sort(key=lambda t: t[0], reverse=True)
    return [name for _, name in runs]


def _collect_stems(run_root: Path) -> List[str]:
    stems_dir = run_root / "stems"
    if not stems_dir.exists():
        return []
    return [p.stem for p in sorted(stems_dir.glob("*.mid")) if p.is_file()]


def _load_plan(run_root: Path) -> GlobalPlan:
    plan_path = run_root / "plan.json"
    if not plan_path.exists():
        raise FileNotFoundError(f"No plan.json at {plan_path}")
    return GlobalPlan.from_dict(_load_json(plan_path))


def _load_lock(run_root: Path) -> Dict[str, Any]:
    lock_path = run_root / "lock.json"
    if not lock_path.exists():
        return {}
    return _load_json(lock_path)


def _touch_session_updated(meta: Dict[str, Any]) -> Dict[str, Any]:
    meta["updated_at"] = int(time.time())
    return meta


class CreateSessionRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    tempo: int = Field(120, gt=0, lt=400)
    key: str = Field("C:maj", min_length=2, max_length=16)
    bars: int = Field(16, gt=0, le=256)


class RegenerateRequest(BaseModel):
    base_run_id: str = Field(..., min_length=2, max_length=12)  # e.g. v1
    choice: str = Field(..., pattern=r"^[1-5]$")


class SessionRunInfo(BaseModel):
    run_id: str
    song_midi_url: Optional[str] = None
    stems: List[str]


class SessionInfo(BaseModel):
    session_id: str
    name: str
    current_run_id: Optional[str] = None
    runs: List[SessionRunInfo]
    created_at: int
    updated_at: int


app = FastAPI(title="IIMGen Web API")

# Allow browser apps (including GitHub Pages) to call this API.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _run_to_info(session_id: str, run_id: str) -> SessionRunInfo:
    run_root = _session_path(session_id) / run_id
    midi_path = run_root / "song.mid"
    stems = _collect_stems(run_root)
    return SessionRunInfo(
        run_id=run_id,
        song_midi_url=(f"/api/sessions/{session_id}/runs/{run_id}/song.mid" if midi_path.exists() else None),
        stems=stems,
    )


def _load_session_meta(session_id: str) -> Dict[str, Any]:
    meta_path = _session_meta_path(session_id)
    if not meta_path.exists():
        raise HTTPException(status_code=404, detail="Session not found.")
    return _load_json(meta_path)


def _session_to_info(session_id: str) -> SessionInfo:
    meta = _load_session_meta(session_id)
    root = _session_path(session_id)
    runs = _list_session_runs(root)
    run_infos = [_run_to_info(session_id, r) for r in runs]
    return SessionInfo(
        session_id=session_id,
        name=str(meta.get("name") or session_id),
        current_run_id=meta.get("current_run_id"),
        runs=run_infos,
        created_at=int(meta.get("created_at") or 0),
        updated_at=int(meta.get("updated_at") or 0),
    )


@app.post("/api/sessions", response_model=SessionInfo)
def create_session(body: CreateSessionRequest) -> SessionInfo:
    """
    Create a new named session (song) and generate the initial run as v1.
    Folder structure:
      web_sessions/<session_id>/session.json
      web_sessions/<session_id>/v1/(song.mid, plan.json, lock.json, stems/*.mid)
    """
    base_config_path = REPO_ROOT / "configs" / "example_pop_8bars.yaml"
    if not base_config_path.exists():
        raise HTTPException(status_code=500, detail="Base config not found on server.")

    session_id = _unique_session_slug(_slugify(body.name))
    session_root = _session_path(session_id)
    session_root.mkdir(parents=True, exist_ok=True)

    config = Config.from_yaml(base_config_path)
    config.global_.tempo = body.tempo
    config.global_.key = body.key
    config.global_.bars = body.bars
    config_dict = config.to_dict()

    run_id = _next_run_id(session_root)  # v1
    run_root = session_root / run_id
    stems_dir = run_root / "stems"
    run_root.mkdir(parents=True, exist_ok=True)
    stems_dir.mkdir(exist_ok=True)

    try:
        generate_song(
            config=config,
            output_path=run_root / "song.mid",
            plan_output_path=run_root / "plan.json",
            device="auto",
            seed=None,
            humanize=False,
            stems_dir=stems_dir,
            lock_output_path=run_root / "lock.json",
            config_snapshot=config_dict,
            require_models=True,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Generation failed: {exc}") from exc

    now = int(time.time())
    meta = {
        "name": body.name.strip(),
        "session_id": session_id,
        "created_at": now,
        "updated_at": now,
        "current_run_id": run_id,
    }
    _save_json(_session_meta_path(session_id), meta)
    return _session_to_info(session_id)


@app.get("/api/sessions", response_model=List[SessionInfo])
def list_sessions() -> List[SessionInfo]:
    """List sessions sorted by most recently updated first."""
    if not WEB_SESSIONS_DIR.exists():
        return []

    sessions: List[SessionInfo] = []
    for p in WEB_SESSIONS_DIR.iterdir():
        if not p.is_dir():
            continue
        meta_path = p / "session.json"
        if not meta_path.exists():
            continue
        session_id = p.name
        sessions.append(_session_to_info(session_id))

    sessions.sort(key=lambda s: s.updated_at, reverse=True)
    return sessions


@app.get("/api/sessions/{session_id}", response_model=SessionInfo)
def get_session(session_id: str) -> SessionInfo:
    return _session_to_info(session_id)


@app.post("/api/sessions/{session_id}/regenerate", response_model=SessionInfo)
def regenerate(session_id: str, body: RegenerateRequest) -> SessionInfo:
    """
    Mirror interactive_session.py regeneration choices:
      1) Melody only
      2) Drums only
      3) Bass only
      4) Melody + Drums
      5) Full song
    """
    session_root = _session_path(session_id)
    if not session_root.exists():
        raise HTTPException(status_code=404, detail="Session not found.")

    base_root = session_root / body.base_run_id
    if not base_root.exists():
        raise HTTPException(status_code=404, detail="Base run not found.")

    new_run_id = _next_run_id(session_root)

    try:
        if body.choice in {"1", "2", "3", "4"}:
            if body.choice == "1":
                only = ["melody"]
            elif body.choice == "2":
                only = ["drums"]
            elif body.choice == "3":
                only = ["bass"]
            else:
                only = ["melody", "drums"]

            plan = _load_plan(base_root)
            lock = _load_lock(base_root)
            snap = lock.get("config_snapshot")
            if not snap:
                raise HTTPException(status_code=400, detail="Base run missing config snapshot.")
            config = Config.from_dict(snap)

            new_root = session_root / new_run_id
            stems_dir = new_root / "stems"
            new_root.mkdir(parents=True, exist_ok=True)
            stems_dir.mkdir(exist_ok=True)

            tracks_to_write: List[Tuple[str, MIDITrack]] = []

            if "drums" in only and config.instruments.drums.enabled:
                d_track = drums.generate_drums(plan, config, device="auto", require_model=False)
                d_track = postprocess_track(d_track, plan, config, "drums", humanize=False)
                tracks_to_write.append(("drums", d_track))  # type: ignore[arg-type]

            if "bass" in only and config.instruments.bass.enabled:
                b_track = bass.generate_bass(plan, config, device="auto", require_model=False)
                b_track = postprocess_track(
                    b_track,
                    plan,
                    config,
                    "bass",
                    humanize=False,
                    snap_chord_tones=True,
                    snap_beats=[1.0, 3.0],
                )
                tracks_to_write.append(("bass", b_track))  # type: ignore[arg-type]

            if "melody" in only and config.instruments.melody.enabled:
                m_track = melody.generate_melody(plan, config, device="auto", seed=None, require_model=False)
                m_track = postprocess_track(
                    m_track,
                    plan,
                    config,
                    "melody",
                    humanize=False,
                    snap_chord_tones=True,
                    snap_beats=[1.0, 3.0],
                )
                tracks_to_write.append(("melody", m_track))  # type: ignore[arg-type]

            for name, tr in tracks_to_write:
                write_midi([tr], plan.tempo, stems_dir / f"{name}.mid")

            # Persist plan + lock so this run can be a future base.
            _save_json(new_root / "plan.json", plan.to_dict())
            _save_json(new_root / "lock.json", lock)

            # Also write a combined song.mid so the web UI can audition
            # this version as a full mix (base stems + regenerated ones).
            all_tracks: Dict[str, MIDITrack] = {}

            # Load base stems
            base_stems_dir = base_root / "stems"
            if base_stems_dir.exists():
                for p in base_stems_dir.glob("*.mid"):
                    tracks, _ = read_midi(p)
                    if tracks:
                        all_tracks[p.stem.lower()] = tracks[0]

            # Override with any newly generated stems for this version
            for name, tr in tracks_to_write:
                all_tracks[name] = tr

            ordered = ["harmony", "drums", "bass", "melody"]
            track_list: List[MIDITrack] = [
                all_tracks[n] for n in ordered if n in all_tracks
            ]
            if track_list:
                write_midi(track_list, plan.tempo, new_root / "song.mid")

        elif body.choice == "5":
            lock = _load_lock(base_root)
            snap = lock.get("config_snapshot")
            if not snap:
                raise HTTPException(status_code=400, detail="Base run missing config snapshot.")
            config = Config.from_dict(snap)

            run_root = session_root / new_run_id
            stems_dir = run_root / "stems"
            run_root.mkdir(parents=True, exist_ok=True)
            stems_dir.mkdir(exist_ok=True)

            generate_song(
                config=config,
                output_path=run_root / "song.mid",
                plan_output_path=run_root / "plan.json",
                device="auto",
                seed=None,
                humanize=False,
                stems_dir=stems_dir,
                lock_output_path=run_root / "lock.json",
                config_snapshot=config.to_dict(),
                require_models=True,
            )
        else:
            raise HTTPException(status_code=400, detail="Invalid choice.")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Regeneration failed: {exc}") from exc

    meta = _load_session_meta(session_id)
    meta["current_run_id"] = new_run_id
    _save_json(_session_meta_path(session_id), _touch_session_updated(meta))
    return _session_to_info(session_id)


@app.get("/api/sessions/{session_id}/runs/{run_id}/song.mid")
def download_session_song_midi(session_id: str, run_id: str) -> FileResponse:
    run_root = _session_path(session_id) / run_id
    midi_path = run_root / "song.mid"
    if not midi_path.exists():
        raise HTTPException(status_code=404, detail="MIDI file not found for this run.")
    meta = _load_session_meta(session_id)
    base = _slugify(str(meta.get("name") or session_id))
    return FileResponse(
        midi_path,
        media_type="audio/midi",
        filename=f"{base}_{run_id}_song.mid",
    )


@app.get("/api/sessions/{session_id}/runs/{run_id}/stems/{stem_name}.mid")
def download_session_stem_midi(session_id: str, run_id: str, stem_name: str) -> FileResponse:
    run_root = _session_path(session_id) / run_id
    midi_path = run_root / "stems" / f"{stem_name}.mid"
    if not midi_path.exists():
        raise HTTPException(status_code=404, detail="Stem MIDI file not found for this run.")
    meta = _load_session_meta(session_id)
    base = _slugify(str(meta.get("name") or session_id))
    return FileResponse(
        midi_path,
        media_type="audio/midi",
        filename=f"{base}_{run_id}_{stem_name}.mid",
    )


# --- Static frontend ---

WEB_DIR = REPO_ROOT / "web"
WEB_DIR.mkdir(exist_ok=True)

app.mount(
    "/",
    StaticFiles(directory=str(WEB_DIR), html=True),
    name="web",
)

