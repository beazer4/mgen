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
from iimgen.midi_utils import write_midi, read_midi, splice_region, MIDITrack  # type: ignore
from iimgen.instruments import drums, bass, melody  # type: ignore
import iimgen.app_state as app_state  # type: ignore


OUT_PATTERN = re.compile(r"^out_(\d+)$")
FIXED_FORM = [
    {"name": "Intro", "bars": 4},
    {"name": "Verse", "bars": 8},
    {"name": "PreChorus", "bars": 4},
    {"name": "Chorus", "bars": 8},
    {"name": "Verse", "bars": 8},
    {"name": "PreChorus", "bars": 4},
    {"name": "Chorus", "bars": 8},
    {"name": "Outro", "bars": 4},
]
FIXED_FORM_LABELS = [
    "Intro",
    "Verse 1",
    "PreChorus 1",
    "Chorus 1",
    "Verse 2",
    "PreChorus 2",
    "Chorus 2",
    "Outro",
]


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


def _prompt_fixed_form_bars() -> list[dict[str, int | str]]:
    """Prompt for bar length of each fixed section position."""
    print("\nSet section lengths (press Enter to keep default).")
    form_with_bars: list[dict[str, int | str]] = []
    for i, section in enumerate(FIXED_FORM):
        label = FIXED_FORM_LABELS[i]
        default_bars = int(section["bars"])
        while True:
            raw = input(f"  {label} bars [{default_bars}]: ").strip()
            if not raw:
                bars = default_bars
                break
            try:
                bars = int(raw)
                if bars <= 0:
                    print("Please enter a positive integer.")
                    continue
                break
            except ValueError:
                print("Please enter a valid integer.")
        form_with_bars.append({"name": section["name"], "bars": bars})
    return form_with_bars


def _apply_fixed_form(config: Config, form_with_bars: list[dict[str, int | str]] | None = None) -> None:
    """Force a fixed pop form and keep global bars in sync."""
    selected_form = form_with_bars or FIXED_FORM
    config.global_.form = selected_form
    config.global_.bars = sum(int(section["bars"]) for section in selected_form)


def _generate_initial_run(config_path: Path | None, session_root: Path, device: str = "auto") -> str:
    """Generate an initial run inside session_root and return its run_id.

    If config_path is None, use the base example_pop_8bars.yaml and
    interactively ask the user for key and tempo overrides.
    """
    if config_path is None:
        base_path = REPO_ROOT / "configs" / "example_pop_8bars.yaml"
        config = Config.from_yaml(base_path)

        print("\nUsing base config: configs/example_pop_8bars.yaml")
        print(f"Current defaults -> Tempo: {config.global_.tempo} BPM, Key: {config.global_.key}")

        # Tempo prompt
        while True:
            tempo_input = input(
                f"Enter tempo BPM (press Enter to keep {config.global_.tempo}): "
            ).strip()
            if not tempo_input:
                break
            try:
                tempo_val = int(tempo_input)
                if tempo_val <= 0:
                    print("Please enter a positive integer for tempo.")
                    continue
                config.global_.tempo = tempo_val
                break
            except ValueError:
                print("Please enter a valid integer for tempo.")

        # Key prompt
        key_input = input(
            f"Enter key (e.g. C:maj or A:min, Enter to keep {config.global_.key}): "
        ).strip()
        if key_input:
            config.global_.key = key_input
    else:
        config = Config.from_yaml(config_path)

    custom_form = _prompt_fixed_form_bars()
    _apply_fixed_form(config, custom_form)
    print("Using fixed song form order: Intro, Verse, PreChorus, Chorus, Verse, PreChorus, Chorus, Outro")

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
    print("  6) Reroll one section instance (e.g. Verse 2)")
    print("  7) Reroll all instances of a section type (e.g. all Verse)")
    print("  q) Quit")
    choice = input("> ").strip().lower()
    return choice


def _section_instances(plan: GlobalPlan) -> list[dict]:
    """Build 1-based section instances in timeline order."""
    counts: dict[str, int] = {}
    items: list[dict] = []
    for sec in plan.form:
        counts[sec.name] = counts.get(sec.name, 0) + 1
        items.append(
            {
                "name": sec.name,
                "index": counts[sec.name],
                "start_bar": sec.start_bar,
                "end_bar": sec.end_bar,
            }
        )
    return items


def _load_existing_stem(base_root: Path, name: str) -> MIDITrack | None:
    """Load an existing stem track if present."""
    stem_path = base_root / "stems" / f"{name}.mid"
    if not stem_path.exists():
        return None
    tracks, _ = read_midi(stem_path)
    if not tracks:
        return None
    return tracks[0]


def _extract_region_relative(
    notes: list[tuple[float, float, int, int]],
    start_bar: int,
    end_bar: int,
    beats_per_bar: float,
) -> list[tuple[float, float, int, int]]:
    """Extract notes from bar range and convert to region-relative beat times."""
    start_beat = (start_bar - 1) * beats_per_bar
    end_beat = end_bar * beats_per_bar
    rel: list[tuple[float, float, int, int]] = []
    for s, e, p, v in notes:
        if e <= start_beat or s >= end_beat:
            continue
        abs_s = max(s, start_beat)
        abs_e = min(e, end_beat)
        if abs_e <= abs_s:
            continue
        rel.append((abs_s - start_beat, abs_e - start_beat, p, v))
    return rel


def _soft_vary_region(
    region_notes: list[tuple[float, float, int, int]],
    is_drum: bool,
    quantize_ticks: float,
    min_pitch: int | None = None,
    max_pitch: int | None = None,
) -> list[tuple[float, float, int, int]]:
    """Apply light variation so output stays basically the same."""
    import random

    out: list[tuple[float, float, int, int]] = []
    for s, e, p, v in region_notes:
        if random.random() < 0.1:
            continue
        dur = max(quantize_ticks, e - s)
        shift = random.choice([-1, 0, 0, 0, 1]) * quantize_ticks
        ns = max(0.0, s + shift)
        ne = ns + dur
        np = p
        if not is_drum and random.random() < 0.3:
            np += random.choice([-2, -1, 1, 2])
            if min_pitch is not None:
                np = max(min_pitch, np)
            if max_pitch is not None:
                np = min(max_pitch, np)
        nv = max(45, min(120, v + random.randint(-7, 7)))
        out.append((ns, ne, np, nv))
    return out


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
    elif choice in {"6", "7"}:
        # Section-level reroll for one occurrence or all occurrences of a section name.
        base_root = session_root / base_run_id
        with open(base_root / "plan.json") as f:
            plan_dict = json.load(f)
        plan = GlobalPlan.from_dict(plan_dict)
        lock = app_state.load_lock(base_run_id)
        snap = lock.get("config_snapshot")
        if not snap:
            raise ValueError("Base run has no config_snapshot; cannot reroll sections.")
        config = Config.from_dict(snap)

        available = _section_instances(plan)
        if not available:
            raise ValueError("No sections found in plan.")

        print("\nSections in this song:")
        for i, sec in enumerate(available, start=1):
            print(f"  {i}) {sec['name']} {sec['index']} (bars {sec['start_bar']}-{sec['end_bar']})")

        targets: list[dict] = []
        if choice == "6":
            while True:
                pick = input("Pick section instance number to reroll: ").strip()
                try:
                    idx = int(pick)
                    if 1 <= idx <= len(available):
                        targets = [available[idx - 1]]
                        break
                except ValueError:
                    pass
                print("Please enter a valid number from the list.")
        else:
            names = sorted({s["name"] for s in available})
            print("\nSection types:")
            for i, n in enumerate(names, start=1):
                print(f"  {i}) {n}")
            while True:
                pick = input("Pick section type to reroll across all occurrences: ").strip()
                try:
                    idx = int(pick)
                    if 1 <= idx <= len(names):
                        chosen = names[idx - 1]
                        targets = [s for s in available if s["name"] == chosen]
                        break
                except ValueError:
                    pass
                print("Please enter a valid number from the list.")

        print("\nChoose instruments:")
        print("  1) melody")
        print("  2) drums")
        print("  3) bass")
        print("  4) melody+drums")
        inst_pick = input("> ").strip()
        if inst_pick == "1":
            only = ["melody"]
        elif inst_pick == "2":
            only = ["drums"]
        elif inst_pick == "3":
            only = ["bass"]
        elif inst_pick == "4":
            only = ["melody", "drums"]
        else:
            raise ValueError("Invalid instrument choice.")

        new_root = session_root / new_run_id
        stems_dir = new_root / "stems"
        new_root.mkdir(parents=True, exist_ok=True)
        stems_dir.mkdir(exist_ok=True)

        beats_per_bar = plan.get_beats_per_bar()
        quantize_ticks = plan.get_quantize_ticks()

        for inst in only:
            old_track = _load_existing_stem(base_root, inst)
            if old_track is None:
                continue

            if inst == "drums" and config.instruments.drums.enabled:
                fresh = drums.generate_drums(plan, config, device=device, require_model=False)
                fresh = postprocess_track(fresh, plan, config, "drums", humanize=False)
            elif inst == "bass" and config.instruments.bass.enabled:
                fresh = bass.generate_bass(plan, config, device=device, require_model=False)
                fresh = postprocess_track(
                    fresh, plan, config, "bass", humanize=False, snap_chord_tones=True, snap_beats=[1.0, 3.0]
                )
            elif inst == "melody" and config.instruments.melody.enabled:
                fresh = melody.generate_melody(plan, config, device=device, seed=None, require_model=False)
                fresh = postprocess_track(
                    fresh, plan, config, "melody", humanize=False, snap_chord_tones=True, snap_beats=[1.0, 3.0]
                )
            else:
                continue

            out_track = old_track
            for target in targets:
                new_region = _extract_region_relative(
                    fresh.notes, target["start_bar"], target["end_bar"], beats_per_bar
                )
                if not new_region:
                    continue
                # If rerolling a later repeated section instance only, keep it close
                # to section 1 by re-using the first occurrence and lightly varying.
                if choice == "6" and target["index"] > 1:
                    first_same = next(
                        (s for s in available if s["name"] == target["name"] and s["index"] == 1),
                        None,
                    )
                    if first_same is not None:
                        base_region = _extract_region_relative(
                            out_track.notes, first_same["start_bar"], first_same["end_bar"], beats_per_bar
                        )
                        if base_region:
                            new_region = _soft_vary_region(
                                base_region, out_track.is_drum, quantize_ticks
                            )
                out_track = splice_region(
                    out_track,
                    start_bar=int(target["start_bar"]),
                    end_bar=int(target["end_bar"]),
                    beats_per_bar=beats_per_bar,
                    new_notes=new_region,
                    quantize_ticks=quantize_ticks,
                )

            write_midi([out_track], plan.tempo, stems_dir / f"{inst}.mid")

        # Keep plan/lock so this run can be reused as next base.
        with open(new_root / "plan.json", "w") as f:
            json.dump(plan.to_dict(), f, indent=2)
        with open(new_root / "lock.json", "w") as f:
            json.dump(lock, f, indent=2)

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
        default=None,
        help=(
            "Optional path to YAML config file. "
            "If omitted, uses configs/example_pop_8bars.yaml and prompts for key and tempo."
        ),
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

        if choice not in {"1", "2", "3", "4", "5", "6", "7"}:
            print("Please choose 1–7 or q.\n")
            continue

        current_run = _regenerate_from_run(
            base_run_id=current_run,
            choice=choice,
            session_root=session_root,
            device=args.device,
        )


if __name__ == "__main__":
    main()

