#!/usr/bin/env python3
"""
Interactive generation session.

Usage (from repo root):

    python scripts/interactive_session.py --config configs/example_pop_8bars.yaml

Flow:
- Create a new out_N/ folder for this session.
- Generate an initial song into out_N/<run_id>/ (song.mid + stems).
- Then repeatedly offer to regenerate selected instruments:
  - Melody only
  - Drums only
  - Bass only
  - Melody + Drums
  - Full song (new chords/harmony/drums/bass/melody)
- Each regeneration writes to a NEW run id inside that same out_N/ folder; no previous
  audio is overwritten and everything for the session stays together.
"""

import argparse
from pathlib import Path
import json
import re
import sys

# Run from repo root
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from iimgen.config import Config
from iimgen.pipeline import generate_song  # type: ignore
from iimgen.plan import GlobalPlan  # type: ignore
from iimgen.postprocess import postprocess_track  # type: ignore
from iimgen.midi_utils import write_midi, MIDITrack  # type: ignore
from iimgen.instruments import drums, bass, melody  # type: ignore
import iimgen.app_state as app_state  # type: ignore


OUT_PATTERN = re.compile(r"^out_(\d+)$")


def _next_out_dir() -> Path:
    """Return path for next out_N in repo root; N is one more than the highest existing."""
    max_n = 0
    for p in REPO_ROOT.iterdir():
        if p.is_dir():
            m = OUT_PATTERN.match(p.name)
            if m:
                max_n = max(max_n, int(m.group(1)))
    return REPO_ROOT / f"out_{max_n + 1}"


def _next_run_id(session_root: Path) -> str:
    """
    Return a simple incremental run id within a session folder.
    Names are v1, v2, v3, ... based on existing subdirectories.
    """
    max_n = 0
    for p in session_root.iterdir():
        if p.is_dir() and p.name.startswith("v"):
            suffix = p.name[1:]
            if suffix.isdigit():
                max_n = max(max_n, int(suffix))
    return f"v{max_n + 1}"


def _generate_initial_run(config_path: Path, session_root: Path, device: str = "auto") -> str:
    """Generate an initial run inside session_root and return its run_id."""
    config = Config.from_yaml(config_path)
    config_dict = config.to_dict()

    run_id = _next_run_id(session_root)
    run_root = session_root / run_id
    stems_dir = run_root / "stems"
    run_root.mkdir(parents=True, exist_ok=True)
    stems_dir.mkdir(exist_ok=True)

    print(f"\nGenerating initial song for session {session_root.name}, run {run_id} ...")
    plan = generate_song(
        config=config,
        output_path=run_root / "song.mid",
        plan_output_path=run_root / "plan.json",
        device=device,
        seed=None,
        humanize=False,
        stems_dir=stems_dir,
        lock_output_path=run_root / "lock.json",
        config_snapshot=config_dict,
        require_models=True,
    )
    print(f"✓ Run {run_id} created at {run_root}")
    print(f"  Tempo: {plan.tempo} BPM, Key: {plan.key}, Bars: {plan.bars}")
    print("  Open this folder's song.mid in your DAW to audition.\n")
    return run_id


def _prompt_choice() -> str:
    """Prompt user for regeneration choice."""
    print("What would you like to regenerate?")
    print("  1) Melody only")
    print("  2) Drums only")
    print("  3) Bass only")
    print("  4) Melody + Drums")
    print("  5) Full song (new chords/harmony/bass/drums/melody)")
    print("  q) Quit")
    choice = input("> ").strip().lower()
    return choice


def _regenerate_from_run(
    base_run_id: str,
    choice: str,
    session_root: Path,
    device: str = "auto",
) -> str:
    """
    Create a new run in session_root based on base_run_id and user choice.

    IMPORTANT:
    - For choices 1–4 we ONLY regenerate and write the selected stems into the
      new version folder; we do NOT touch or rewrite any other stems or a combined
      song.mid. You can mix and match stems from different versions in your DAW.
    - For choice 5 we generate a completely new song (all stems + song.mid).
    """
    new_run_id = _next_run_id(session_root)

    if choice in {"1", "2", "3", "4"}:
        if choice == "1":
            only = ["melody"]
        elif choice == "2":
            only = ["drums"]
        elif choice == "3":
            only = ["bass"]
        else:  # "4"
            only = ["melody", "drums"]

        print(f"\nRegenerating {', '.join(only)} from run {base_run_id} ...")

        # Load plan and config snapshot from the base run so we keep the same
        # chords/structure, and only the selected stems change.
        base_root = session_root / base_run_id
        with open(base_root / "plan.json") as f:
            plan_dict = json.load(f)
        plan = GlobalPlan.from_dict(plan_dict)

        lock = app_state.load_lock(base_run_id)
        snap = lock.get("config_snapshot")
        if not snap:
            raise ValueError("Base run has no config_snapshot; cannot regenerate stems.")
        config = Config.from_dict(snap)

        new_root = session_root / new_run_id
        stems_dir = new_root / "stems"
        new_root.mkdir(parents=True, exist_ok=True)
        stems_dir.mkdir(exist_ok=True)

        # Generate only the requested stems and write them out individually.
        tracks_to_write: list[MIDITrack] = []

        if "drums" in only and config.instruments.drums.enabled:
            d_track = drums.generate_drums(plan, config, device=device, require_model=False)
            d_track = postprocess_track(
                d_track, plan, config, "drums", humanize=False
            )
            tracks_to_write.append(("drums", d_track))  # type: ignore[arg-type]

        if "bass" in only and config.instruments.bass.enabled:
            b_track = bass.generate_bass(plan, config, device=device, require_model=False)
            b_track = postprocess_track(
                b_track, plan, config, "bass",
                humanize=False, snap_chord_tones=True, snap_beats=[1.0, 3.0]
            )
            tracks_to_write.append(("bass", b_track))  # type: ignore[arg-type]

        if "melody" in only and config.instruments.melody.enabled:
            m_track = melody.generate_melody(plan, config, device=device, seed=None, require_model=False)
            m_track = postprocess_track(
                m_track, plan, config, "melody",
                humanize=False, snap_chord_tones=True, snap_beats=[1.0, 3.0]
            )
            tracks_to_write.append(("melody", m_track))  # type: ignore[arg-type]

        for name, tr in tracks_to_write:
            write_midi([tr], plan.tempo, stems_dir / f"{name}.mid")

        # Also persist the plan and lock so that future regenerations can use
        # this version as a base without errors. We keep the structure identical
        # to the base run (same plan and lock contents).
        with open(new_root / "plan.json", "w") as f:
            json.dump(plan.to_dict(), f, indent=2)
        with open(new_root / "lock.json", "w") as f:
            json.dump(lock, f, indent=2)

    elif choice == "5":
        # Full-song regeneration using the original config snapshot stored in the lock.
        print(f"\nRegenerating FULL song (new chords and all instruments) based on run {base_run_id} ...")
        lock = app_state.load_lock(base_run_id)
        snap = lock.get("config_snapshot")
        if not snap:
            raise ValueError("Base run has no config_snapshot; cannot regenerate full song.")

        config = Config.from_dict(snap)
        run_root = session_root / new_run_id
        stems_dir = run_root / "stems"
        run_root.mkdir(parents=True, exist_ok=True)
        stems_dir.mkdir(exist_ok=True)

        plan = generate_song(
            config=config,
            output_path=run_root / "song.mid",
            plan_output_path=run_root / "plan.json",
            device=device,
            seed=None,
            humanize=False,
            stems_dir=stems_dir,
            lock_output_path=run_root / "lock.json",
            config_snapshot=config.to_dict(),
            require_models=True,
        )
    else:
        raise ValueError("Invalid choice")

    new_root = session_root / new_run_id
    print(f"✓ New run {new_run_id} created at {new_root}")
    print(f"  Tempo: {plan.tempo} BPM, Key: {plan.key}, Bars: {plan.bars}")
    print("  Open this folder's song.mid in your DAW to audition.\n")
    return new_run_id


def main() -> None:
    parser = argparse.ArgumentParser(description="Interactive song generation session.")
    parser.add_argument(
        "--config",
        type=Path,
        default=REPO_ROOT / "configs" / "example_pop_8bars.yaml",
        help="Path to YAML config file (default: configs/example_pop_8bars.yaml)",
    )
    parser.add_argument(
        "--device",
        type=str,
        default="auto",
        choices=["auto", "cpu", "cuda", "mps"],
        help="Device to use (default: auto)",
    )
    args = parser.parse_args()

    # Create a new out_N folder for this interactive session and ensure all
    # runs live under that one folder.
    session_root = _next_out_dir()
    session_root.mkdir(parents=True, exist_ok=True)
    # Point the app_state RUNS_DIR to this session folder so regenerate_song's
    # helpers read/write from here.
    app_state.RUNS_DIR = session_root

    print(f"Session folder: {session_root}")

    current_run = _generate_initial_run(args.config, session_root=session_root, device=args.device)

    while True:
        choice = _prompt_choice()
        if choice in ("q", "quit", "exit"):
            print("Exiting interactive session.")
            break

        if choice not in {"1", "2", "3", "4", "5"}:
            print("Please choose 1–5 or q.\n")
            continue

        current_run = _regenerate_from_run(
            base_run_id=current_run,
            choice=choice,
            session_root=session_root,
            device=args.device,
        )


if __name__ == "__main__":
    main()

