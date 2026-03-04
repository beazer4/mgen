"""CLI entrypoint for iimgen."""

import argparse
from pathlib import Path
from .config import Config
from .pipeline import generate_song, regenerate_song
from .app_state import RUNS_DIR, create_run_id
from .eval import evaluate_midi_file


def main():
    """Main CLI entrypoint."""
    parser = argparse.ArgumentParser(
        description="Instrument-Independent AI Music Generator"
    )
    subparsers = parser.add_subparsers(dest="command", help="Command to run")
    
    # Generate command
    gen_parser = subparsers.add_parser("generate", help="Generate a song")
    gen_parser.add_argument(
        "--config",
        type=Path,
        required=True,
        help="Path to YAML config file"
    )
    gen_parser.add_argument(
        "--out",
        type=Path,
        default=Path("out/song.mid"),
        help="Output MIDI file path (default: out/song.mid)"
    )
    gen_parser.add_argument(
        "--plan-out",
        type=Path,
        default=None,
        help="Output plan JSON file path (default: same as --out with .json)"
    )
    gen_parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="Random seed for reproducibility"
    )
    gen_parser.add_argument(
        "--device",
        type=str,
        default="auto",
        choices=["auto", "cpu", "cuda", "mps"],
        help="Device to use (default: auto)"
    )
    gen_parser.add_argument(
        "--humanize",
        action="store_true",
        help="Add humanization to timing"
    )
    gen_parser.add_argument(
        "--stems-dir",
        type=Path,
        default=None,
        help="Also write each track as a separate MIDI file in this directory (e.g. out/)"
    )
    
    # Regenerate command
    regen_parser = subparsers.add_parser("regenerate", help="Regenerate only selected stems from a previous run")
    regen_parser.add_argument(
        "--base-run",
        type=str,
        required=True,
        help="Run ID of the run to use as base (plan + other stems)"
    )
    regen_parser.add_argument(
        "--only",
        type=str,
        nargs="+",
        default=["melody"],
        help="Instruments to regenerate (default: melody). e.g. --only melody drums"
    )
    regen_parser.add_argument(
        "--out-run",
        type=str,
        default=None,
        help="Output run ID (default: new id)"
    )
    regen_parser.add_argument(
        "--runs-dir",
        type=Path,
        default=RUNS_DIR,
        help="Runs directory (default: runs/)"
    )
    regen_parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="Override seed for regenerated stems"
    )
    regen_parser.add_argument(
        "--no-keep-seeds",
        action="store_true",
        help="Do not keep existing seeds; use --seed for all regenerated"
    )
    regen_parser.add_argument(
        "--device",
        type=str,
        default="auto",
        choices=["auto", "cpu", "cuda", "mps"],
    )
    regen_parser.add_argument(
        "--humanize",
        action="store_true",
    )

    # Eval command
    eval_parser = subparsers.add_parser("eval", help="Evaluate a MIDI file")
    eval_parser.add_argument(
        "--midi",
        type=Path,
        required=True,
        help="Path to MIDI file to evaluate"
    )
    eval_parser.add_argument(
        "--report",
        type=Path,
        default=Path("out/report.json"),
        help="Output report JSON file path (default: out/report.json)"
    )
    eval_parser.add_argument(
        "--plan",
        type=Path,
        default=None,
        help="Path to plan JSON file (optional)"
    )
    eval_parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to config YAML file (optional)"
    )
    
    args = parser.parse_args()
    
    if args.command == "generate":
        # Ensure output directory exists
        args.out.parent.mkdir(parents=True, exist_ok=True)
        
        # Set default plan output
        if args.plan_out is None:
            args.plan_out = args.out.with_suffix(".json")
        args.plan_out.parent.mkdir(parents=True, exist_ok=True)
        if args.stems_dir is not None:
            args.stems_dir.mkdir(parents=True, exist_ok=True)
        
        # Load config
        config = Config.from_yaml(args.config)
        
        # Generate
        print(f"Generating song from {args.config}...")
        print(f"Output: {args.out}")
        print(f"Plan: {args.plan_out}")
        if args.stems_dir is not None:
            print(f"Stems: {args.stems_dir}")
        
        plan = generate_song(
            config=config,
            output_path=args.out,
            plan_output_path=args.plan_out,
            device=args.device,
            seed=args.seed,
            humanize=args.humanize,
            stems_dir=args.stems_dir,
            # CLI keeps the old behaviour: if a model cannot be used we fall
            # back to deterministic patterns instead of failing the command.
            require_models=False,
        )
        
        print(f"✓ Generated {args.out}")
        print(f"✓ Saved plan to {args.plan_out}")
        if args.stems_dir is not None:
            print(f"✓ Stems written to {args.stems_dir}")
        print(f"  Tempo: {plan.tempo} BPM")
        print(f"  Key: {plan.key}")
        print(f"  Bars: {plan.bars}")
        print(f"  Chords: {len(plan.chord_timeline)} events")

    elif args.command == "regenerate":
        from .app_state import run_exists

        if not run_exists(args.base_run):
            print(f"Error: base run '{args.base_run}' not found (no plan.json)")
            raise SystemExit(1)
        out_run = args.out_run or create_run_id()
        per_stem = {name: args.seed for name in args.only} if args.seed is not None else None
        plan = regenerate_song(
            base_run_id=args.base_run,
            only_instruments=args.only,
            output_run_id=out_run,
            run_root=args.runs_dir,
            config=None,
            device=args.device,
            per_stem_seeds=per_stem,
            keep_seeds=not args.no_keep_seeds,
            humanize=args.humanize,
        )
        print(f"✓ Regenerated to run {out_run}")
        print(f"  Regenerated: {', '.join(args.only)}")

    elif args.command == "eval":
        # Ensure output directory exists
        args.report.parent.mkdir(parents=True, exist_ok=True)
        
        print(f"Evaluating {args.midi}...")
        
        results = evaluate_midi_file(
            midi_path=args.midi,
            report_path=args.report,
            plan_path=args.plan,
            config_path=args.config
        )
        
        print(f"✓ Evaluation complete")
        print(f"✓ Report saved to {args.report}")
        print(f"  Tracks: {results['num_tracks']}")
        for track_name, track_data in results["tracks"].items():
            print(f"  - {track_name}: {track_data['num_notes']} notes")
            if "quantization" in track_data:
                q = track_data["quantization"]
                print(f"    Quantization: {q['count']} off-grid notes")
            if "chord_tone_adherence" in track_data:
                cta = track_data["chord_tone_adherence"]
                if not cta.get("skipped"):
                    print(f"    Chord tones: {cta['count']} violations")
    
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
