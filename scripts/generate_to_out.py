#!/usr/bin/env python3
"""
Generate a full song and write all MIDI files to a new out_N folder.
Run from repo root:  python scripts/generate_to_out.py

Each run creates out_1, out_2, out_3, ... so nothing gets overwritten.
By default each run is slightly different (no fixed seed). Use --seed 123 for reproducibility.
Drag song.mid or stems from that folder into GarageBand.
"""

import argparse
import re
import sys
from pathlib import Path

# Run from repo root
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from iimgen.config import Config
from iimgen.pipeline import generate_song

CONFIG_PATH = REPO_ROOT / "configs" / "example_pop_8bars.yaml"
OUT_PATTERN = re.compile(r"^out_(\d+)$")


def next_out_dir():
    """Return path for next out_N in repo root; N is one more than the highest existing."""
    max_n = 0
    for p in REPO_ROOT.iterdir():
        if p.is_dir():
            m = OUT_PATTERN.match(p.name)
            if m:
                max_n = max(max_n, int(m.group(1)))
    return REPO_ROOT / f"out_{max_n + 1}"


def main():
    parser = argparse.ArgumentParser(description="Generate a song to a new out_N folder.")
    parser.add_argument(
        "--config",
        type=Path,
        default=CONFIG_PATH,
        help="Path to YAML config file (default: configs/example_pop_8bars.yaml)",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="Fixed random seed for reproducible runs (omit for a different result each time)",
    )
    args = parser.parse_args()

    out_dir = next_out_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    config = Config.from_yaml(args.config)

    # For the simple demo script we keep timing tight and quantized so things
    # feel locked-in rather than "uncanny": no swing, no extra humanization.
    # (The CLI still exposes swing/humanize if you want looser timing.)
    config.global_.swing = 0.0

    print(f"Writing to {out_dir.name}/ ...")
    if args.seed is not None:
        print(f"Using seed {args.seed} (reproducible).")
    else:
        print("No seed set — this run will be slightly different from others.")
    print("Generating song...")
    try:
        plan = generate_song(
            config=config,
            output_path=out_dir / "song.mid",
            plan_output_path=out_dir / "song.json",
            stems_dir=out_dir,
            seed=args.seed,
            humanize=False,  # keep everything snapped to the grid
            # For this convenience script we want to be strict: if any of the
            # Hugging Face models (chords or Orpheus-based instruments) cannot
            # be used, the run should fail and no MIDI should be written.
            require_models=True,
        )
    except RuntimeError as e:
        # Surface a clear, friendly error and do not leave behind half-baked
        # MIDI files. The empty out_N folder is kept so you can see that this
        # run occurred.
        print(f"ERROR: generation failed because a required model was not usable:")
        print(f"  {e}")
        return

    print(f"Done. Tempo: {plan.tempo} BPM, Key: {plan.key}, Bars: {plan.bars}")
    print(f"Drag {out_dir}/song.mid or any .mid from {out_dir}/ into GarageBand.")


if __name__ == "__main__":
    main()
