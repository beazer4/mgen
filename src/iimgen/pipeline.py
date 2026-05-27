"""Main pipeline orchestrator."""

import json
import random
from pathlib import Path
from typing import Dict, List, Optional

from .config import Config
from .plan import GlobalPlan, FormSection, ChordEvent
from .midi_utils import write_midi, MIDITrack
from .instruments import chords, drums, bass, melody, harmony
from .postprocess import postprocess_track


def build_plan(
    config: Config,
    device: str = "auto",
    require_models: bool = False,
) -> GlobalPlan:
    """Build global plan from config."""
    # Build form sections
    form_sections = []
    current_bar = 1
    for section in config.global_.form:
        form_sections.append(FormSection(
            name=section.name,
            start_bar=current_bar,
            end_bar=current_bar + section.bars - 1
        ))
        current_bar += section.bars
    
    # Create plan first (needed for chord generation)
    plan = GlobalPlan(
        tempo=config.global_.tempo,
        time_signature=config.global_.time_signature,
        key=config.global_.key,
        bars=config.global_.bars,
        swing=config.global_.swing,
        quantize=config.global_.quantize,
        form=form_sections,
        chord_timeline=[]  # Will be set after chord generation
    )
    
    # Generate chords with plan context
    plan.chord_timeline = chords.generate_chords(
        config,
        plan,
        device=device,
        require_model=require_models,
    )
    
    return plan


def generate_instrument_tracks(
    plan: GlobalPlan,
    config: Config,
    device: str = "auto",
    humanize: bool = False,
    require_models: bool = False,
    per_stem_seeds: Optional[Dict[str, Optional[int]]] = None,
    global_seed: Optional[int] = None,
) -> Dict[str, MIDITrack]:
    """
    Generate harmony, drums, bass, melody for an existing plan (no file I/O).
    Returns stem name -> MIDITrack (lowercase keys).
    """
    tracks: Dict[str, MIDITrack] = {}

    if config.instruments.harmony.enabled:
        harmony_track = harmony.generate_harmony(
            plan,
            voicing=config.instruments.harmony.voicing or "block",
        )
        harmony_track = postprocess_track(
            harmony_track,
            plan,
            config,
            "harmony",
            humanize=humanize,
            snap_chord_tones=False,
        )
        tracks["harmony"] = harmony_track

    if config.instruments.drums.enabled:
        drums_track = drums.generate_drums(
            plan,
            config,
            device=device,
            require_model=require_models,
        )
        drums_track = postprocess_track(
            drums_track,
            plan,
            config,
            "drums",
            humanize=humanize,
        )
        tracks["drums"] = drums_track

    if config.instruments.bass.enabled:
        bass_track = bass.generate_bass(
            plan,
            config,
            device=device,
            require_model=require_models,
        )
        bass_track = postprocess_track(
            bass_track,
            plan,
            config,
            "bass",
            humanize=humanize,
            snap_chord_tones=True,
            snap_beats=[1.0, 3.0],
        )
        tracks["bass"] = bass_track

    if config.instruments.melody.enabled:
        melody_seed = _seed_for(per_stem_seeds, "melody", global_seed)
        if melody_seed is not None:
            random.seed(melody_seed)
        melody_track = melody.generate_melody(
            plan,
            config,
            device=device,
            seed=melody_seed,
            require_model=require_models,
        )
        melody_track = postprocess_track(
            melody_track,
            plan,
            config,
            "melody",
            humanize=humanize,
            snap_chord_tones=True,
            snap_beats=[1.0, 3.0],
        )
        tracks["melody"] = melody_track

    return tracks


def _seed_for(per_stem_seeds: Optional[Dict[str, Optional[int]]], name: str, global_seed: Optional[int]) -> Optional[int]:
    """Resolve seed for an instrument: per-stem override or global."""
    if per_stem_seeds and name in per_stem_seeds:
        return per_stem_seeds[name]
    return global_seed


def generate_song(
    config: Config,
    output_path: Path,
    plan_output_path: Optional[Path] = None,
    device: str = "auto",
    seed: Optional[int] = None,
    humanize: bool = False,
    stems_dir: Optional[Path] = None,
    lock_output_path: Optional[Path] = None,
    per_stem_seeds: Optional[Dict[str, Optional[int]]] = None,
    config_snapshot: Optional[Dict] = None,
    require_models: bool = False,
) -> GlobalPlan:
    """Generate a complete song. Optionally save stems and lock.json."""
    if seed is not None:
        random.seed(seed)
    lock_seeds: Dict[str, Optional[int]] = {}

    # Build plan (this may raise if strict model usage is required and
    # chord generation had to fall back to a fixed pattern instead of
    # using the MusicLang model).
    plan = build_plan(config, device=device, require_models=require_models)

    # Generate tracks (order: harmony, drums, bass, melody)
    tracks: List[MIDITrack] = []

    if config.instruments.harmony.enabled:
        harmony_track = harmony.generate_harmony(
            plan,
            voicing=config.instruments.harmony.voicing or "block"
        )
        harmony_track = postprocess_track(
            harmony_track,
            plan,
            config,
            "harmony",
            humanize=humanize,
            snap_chord_tones=False
        )
        tracks.append(harmony_track)
        lock_seeds["harmony"] = None

    if config.instruments.drums.enabled:
        # In strict mode, Orpheus must be usable for drums or we abort.
        drums_track = drums.generate_drums(
            plan,
            config,
            device=device,
            require_model=require_models,
        )
        drums_track = postprocess_track(
            drums_track,
            plan,
            config,
            "drums",
            humanize=humanize
        )
        tracks.append(drums_track)
        lock_seeds["drums"] = _seed_for(per_stem_seeds, "drums", seed)

    if config.instruments.bass.enabled:
        bass_track = bass.generate_bass(
            plan,
            config,
            device=device,
            require_model=require_models,
        )
        bass_track = postprocess_track(
            bass_track,
            plan,
            config,
            "bass",
            humanize=humanize,
            snap_chord_tones=True,
            snap_beats=[1.0, 3.0]
        )
        tracks.append(bass_track)
        lock_seeds["bass"] = _seed_for(per_stem_seeds, "bass", seed)

    if config.instruments.melody.enabled:
        melody_seed = _seed_for(per_stem_seeds, "melody", seed)
        if melody_seed is not None:
            random.seed(melody_seed)
        melody_track = melody.generate_melody(
            plan,
            config,
            device=device,
            seed=melody_seed,
            require_model=require_models,
        )
        melody_track = postprocess_track(
            melody_track,
            plan,
            config,
            "melody",
            humanize=humanize,
            snap_chord_tones=True,
            snap_beats=[1.0, 3.0]
        )
        tracks.append(melody_track)
        lock_seeds["melody"] = melody_seed

    # Write combined MIDI
    write_midi(tracks, plan.tempo, output_path)

    # Save stems
    if stems_dir:
        stems_dir.mkdir(parents=True, exist_ok=True)
        for track in tracks:
            name = track.name.lower()
            write_midi([track], plan.tempo, stems_dir / f"{name}.mid")

    # Save plan
    if plan_output_path:
        with open(plan_output_path, "w") as f:
            json.dump(plan.to_dict(), f, indent=2)

    # Save lock
    if lock_output_path:
        lock = {
            "seeds": lock_seeds,
            "directives": [],
            "style_controls": {},
        }
        if config_snapshot is not None:
            lock["config_snapshot"] = config_snapshot
        with open(lock_output_path, "w") as f:
            json.dump(lock, f, indent=2)

    return plan


# Canonical stem order for merged output
STEM_ORDER = ["harmony", "drums", "bass", "melody"]


def regenerate_song(
    base_run_id: str,
    only_instruments: List[str],
    output_run_id: str,
    run_root: Path,
    config: Optional[Config] = None,
    device: str = "auto",
    per_stem_seeds: Optional[Dict[str, Optional[int]]] = None,
    keep_seeds: bool = True,
    humanize: bool = False,
) -> GlobalPlan:
    """
    Regenerate only the selected instruments using plan and other stems from base run.
    Writes to run_root / output_run_id (plan, stems, song.mid, lock).
    If config is None, load from base run lock config_snapshot.
    """
    from .app_state import load_plan, load_stems, load_lock, get_run_path, save_run

    plan = load_plan(base_run_id)
    stems, _ = load_stems(base_run_id)
    lock = load_lock(base_run_id)

    if config is None:
        snap = lock.get("config_snapshot")
        if not snap:
            raise ValueError("Base run has no config_snapshot; pass config explicitly.")
        config = Config.from_dict(snap)

    only_set = {s.lower() for s in only_instruments}
    new_seeds = dict(lock.get("seeds", {}))
    if per_stem_seeds:
        for k, v in per_stem_seeds.items():
            if not keep_seeds or k in only_set:
                new_seeds[k] = v

    tracks_by_name: Dict[str, MIDITrack] = dict(stems)
    lock_seeds: Dict[str, Optional[int]] = dict(new_seeds)

    # Regenerate selected stems
    if "harmony" in only_set and config.instruments.harmony.enabled:
        harmony_track = harmony.generate_harmony(
            plan,
            voicing=config.instruments.harmony.voicing or "block"
        )
        harmony_track = postprocess_track(
            harmony_track, plan, config, "harmony",
            humanize=humanize, snap_chord_tones=False
        )
        tracks_by_name["harmony"] = harmony_track
        lock_seeds["harmony"] = None

    if "drums" in only_set and config.instruments.drums.enabled:
        drums_track = drums.generate_drums(plan, config, device=device)
        drums_track = postprocess_track(
            drums_track, plan, config, "drums", humanize=humanize
        )
        tracks_by_name["drums"] = drums_track
        lock_seeds["drums"] = new_seeds.get("drums")

    if "bass" in only_set and config.instruments.bass.enabled:
        bass_track = bass.generate_bass(plan, config, device=device)
        bass_track = postprocess_track(
            bass_track, plan, config, "bass",
            humanize=humanize, snap_chord_tones=True, snap_beats=[1.0, 3.0]
        )
        tracks_by_name["bass"] = bass_track
        lock_seeds["bass"] = new_seeds.get("bass")

    if "melody" in only_set and config.instruments.melody.enabled:
        melody_seed = new_seeds.get("melody")
        if melody_seed is not None:
            random.seed(melody_seed)
        melody_track = melody.generate_melody(plan, config, device=device, seed=melody_seed)
        melody_track = postprocess_track(
            melody_track, plan, config, "melody",
            humanize=humanize, snap_chord_tones=True, snap_beats=[1.0, 3.0]
        )
        tracks_by_name["melody"] = melody_track
        lock_seeds["melody"] = melody_seed

    # Build track list in canonical order
    tracks = []
    for name in STEM_ORDER:
        if name in tracks_by_name:
            tracks.append(tracks_by_name[name])

    out_root = run_root / output_run_id
    out_root.mkdir(parents=True, exist_ok=True)
    stems_dir = out_root / "stems"
    stems_dir.mkdir(exist_ok=True)
    for track in tracks:
        write_midi([track], plan.tempo, stems_dir / f"{track.name.lower()}.mid")
    write_midi(tracks, plan.tempo, out_root / "song.mid")
    with open(out_root / "plan.json", "w") as f:
        json.dump(plan.to_dict(), f, indent=2)
    new_lock = {
        "seeds": lock_seeds,
        "directives": lock.get("directives", []),
        "style_controls": lock.get("style_controls", {}),
        "config_snapshot": lock.get("config_snapshot"),
    }
    with open(out_root / "lock.json", "w") as f:
        json.dump(new_lock, f, indent=2)

    return plan
