"""
Build one full song from five independent pillars (intro, verse, prechorus,
chorus, outro), each with its own chord timeline, then splice into:

Intro, Verse, PreChorus, Chorus, Verse, PreChorus, Chorus, Outro

Slot lengths are 0–16 bars; 0 skips that slot. Repeated slots reuse the same
pillar audio with light variation (except harmony, which follows chords).
"""

from __future__ import annotations

import copy
import random
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

from .config import Config
from .midi_utils import MIDITrack, read_midi, write_midi, tempo_from_run_plan
from .plan import GlobalPlan, FormSection, ChordEvent
from .pipeline import build_plan, generate_instrument_tracks
from .instruments import harmony, drums, bass, melody
from .postprocess import postprocess_track

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_CHORDS_YAML = REPO_ROOT / "configs" / "example_pop_8bars.yaml"

SLOT_SPECS: List[Tuple[str, str]] = [
    ("Intro", "intro"),
    ("Verse", "verse"),
    ("PreChorus", "prechorus"),
    ("Chorus", "chorus"),
    ("Verse", "verse"),
    ("PreChorus", "prechorus"),
    ("Chorus", "chorus"),
    ("Outro", "outro"),
]

PILLAR_ORDER = ["intro", "verse", "prechorus", "chorus", "outro"]


def _load_chords_block() -> Dict[str, Any]:
    with open(DEFAULT_CHORDS_YAML, "r") as f:
        data = yaml.safe_load(f)
    chords = data.get("chords") or {}
    chords.setdefault("mode", "roman_list")
    return chords


def _default_instruments_dict() -> Dict[str, Any]:
    return {
        "drums": {"enabled": True, "temperature": 1.0},
        "bass": {"enabled": True, "temperature": 1.0, "range": ["E1", "C3"]},
        "harmony": {"enabled": True, "voicing": "block"},
        "melody": {"enabled": True, "temperature": 1.0, "range": ["C4", "A5"]},
    }


def base_config_dict(
    key: str,
    tempo: int,
    time_signature: str = "4/4",
    swing: float = 0.0,
    quantize: str = "1/16",
) -> Dict[str, Any]:
    return {
        "global": {
            "tempo": int(tempo),
            "time_signature": time_signature,
            "key": str(key),
            "bars": 1,
            "swing": float(swing),
            "quantize": quantize,
            "form": [{"name": "A", "bars": 1}],
        },
        "chords": _load_chords_block(),
        "instruments": _default_instruments_dict(),
    }


def _config_for_pillar_bars(base: Dict[str, Any], pillar_id: str, bars: int) -> Config:
    d = copy.deepcopy(base)
    d["global"]["bars"] = int(bars)
    d["global"]["form"] = [{"name": pillar_id, "bars": int(bars)}]
    return Config.from_dict(d)


def _pillar_generation_bars(slot_lengths: List[int]) -> Dict[str, int]:
    L = slot_lengths
    return {
        "intro": L[0],
        "verse": max(L[1], L[4]) if (L[1] > 0 or L[4] > 0) else 0,
        "prechorus": max(L[2], L[5]) if (L[2] > 0 or L[5] > 0) else 0,
        "chorus": max(L[3], L[6]) if (L[3] > 0 or L[6] > 0) else 0,
        "outro": L[7],
    }


def _soft_vary_notes(
    notes: List[Tuple[float, float, int, int]],
    is_drum: bool,
    quantize_ticks: float,
) -> List[Tuple[float, float, int, int]]:
    out: List[Tuple[float, float, int, int]] = []
    for s, e, p, v in notes:
        if random.random() < 0.08:
            continue
        dur = max(quantize_ticks, e - s)
        shift = random.choice([-1, 0, 0, 0, 1]) * quantize_ticks
        ns = max(0.0, s + shift)
        ne = ns + dur
        np = p
        if not is_drum and random.random() < 0.25:
            np += random.choice([-2, -1, 1, 2])
        nv = max(45, min(120, v + random.randint(-6, 6)))
        out.append((ns, ne, np, nv))
    return sorted(out, key=lambda n: n[0])


def _extract_notes_bars(
    notes: List[Tuple[float, float, int, int]],
    start_bar: int,
    num_bars: int,
    beats_per_bar: float,
) -> List[Tuple[float, float, int, int]]:
    if num_bars <= 0:
        return []
    t0 = (start_bar - 1) * beats_per_bar
    t1 = (start_bar - 1 + num_bars) * beats_per_bar
    out: List[Tuple[float, float, int, int]] = []
    for s, e, p, v in notes:
        if e <= t0 or s >= t1:
            continue
        a0 = max(s, t0)
        a1 = min(e, t1)
        if a1 <= a0:
            continue
        out.append((a0 - t0, a1 - t0, p, v))
    return sorted(out, key=lambda n: n[0])


def _tile_notes_to_bars(
    notes: List[Tuple[float, float, int, int]],
    pillar_bars: int,
    target_bars: int,
    beats_per_bar: float,
    quantize_ticks: float,
) -> List[Tuple[float, float, int, int]]:
    if target_bars <= 0 or pillar_bars <= 0:
        return []
    pillar_len = pillar_bars * beats_per_bar
    target_len = target_bars * beats_per_bar
    base = _extract_notes_bars(notes, 1, pillar_bars, beats_per_bar)
    if target_bars <= pillar_bars:
        return _extract_notes_bars(notes, 1, target_bars, beats_per_bar)
    out: List[Tuple[float, float, int, int]] = []
    beat_offset = 0.0
    n_full = target_bars // pillar_bars
    remainder = target_bars % pillar_bars
    for _ in range(n_full):
        for s, e, p, v in base:
            out.append((s + beat_offset, e + beat_offset, p, v))
        beat_offset += pillar_len
    if remainder > 0:
        partial = _extract_notes_bars(notes, 1, remainder, beats_per_bar)
        for s, e, p, v in partial:
            out.append((s + beat_offset, e + beat_offset, p, v))
    out = [(s, min(e, target_len), p, v) for s, e, p, v in out if s < target_len and min(e, target_len) > s]
    return sorted(out, key=lambda n: n[0])


def _shift_notes(
    notes: List[Tuple[float, float, int, int]], delta: float
) -> List[Tuple[float, float, int, int]]:
    return [(s + delta, e + delta, p, v) for s, e, p, v in notes]


def _merge_chord_events_fixed(
    events: List[ChordEvent],
    offset_beats: float,
    beats_per_bar: float,
) -> List[ChordEvent]:
    merged: List[ChordEvent] = []
    for ev in events:
        t = ev.time + offset_beats
        bar = int(t // beats_per_bar) + 1
        beat_in_bar = t % beats_per_bar
        merged.append(ChordEvent(time=t, chord=ev.chord, bar=bar, beat=beat_in_bar + 1.0))
    return merged


def _extract_chord_events_bars(
    events: List[ChordEvent],
    start_bar: int,
    num_bars: int,
    beats_per_bar: float,
) -> List[ChordEvent]:
    if num_bars <= 0:
        return []
    t0 = (start_bar - 1) * beats_per_bar
    t1 = (start_bar - 1 + num_bars) * beats_per_bar
    out: List[ChordEvent] = []
    for ev in events:
        if ev.time >= t1 or ev.time < t0:
            continue
        rel_t = ev.time - t0
        out.append(
            ChordEvent(
                time=rel_t,
                chord=ev.chord,
                bar=int(rel_t // beats_per_bar) + 1,
                beat=1.0,
            )
        )
    return out


def _tile_chord_events(
    events: List[ChordEvent],
    pillar_bars: int,
    target_bars: int,
    beats_per_bar: float,
) -> List[ChordEvent]:
    if target_bars <= 0 or pillar_bars <= 0:
        return []
    if target_bars <= pillar_bars:
        return _extract_chord_events_bars(events, 1, target_bars, beats_per_bar)
    slice0 = _extract_chord_events_bars(events, 1, pillar_bars, beats_per_bar)
    out: List[ChordEvent] = []
    pillar_len = pillar_bars * beats_per_bar
    beat_off = 0.0
    n_full = target_bars // pillar_bars
    rem = target_bars % pillar_bars
    for _ in range(n_full):
        for ev in slice0:
            out.append(
                ChordEvent(
                    time=ev.time + beat_off,
                    chord=ev.chord,
                    bar=int((ev.time + beat_off) // beats_per_bar) + 1,
                    beat=1.0,
                )
            )
        beat_off += pillar_len
    if rem > 0:
        tail = _extract_chord_events_bars(events, 1, rem, beats_per_bar)
        for ev in tail:
            out.append(
                ChordEvent(
                    time=ev.time + beat_off,
                    chord=ev.chord,
                    bar=int((ev.time + beat_off) // beats_per_bar) + 1,
                    beat=1.0,
                )
            )
    return sorted(out, key=lambda e: e.time)


def save_pillar_stems(run_root: Path, tempo: int, pillar_tracks: Dict[str, Dict[str, MIDITrack]]) -> None:
    root = run_root / "pillars"
    for pid, tracks in pillar_tracks.items():
        d = root / pid
        d.mkdir(parents=True, exist_ok=True)
        for stem, tr in tracks.items():
            write_midi([tr], tempo, d / f"{stem.lower()}.mid")


def load_pillar_tracks_from_disk(run_root: Path) -> Dict[str, Dict[str, MIDITrack]]:
    out: Dict[str, Dict[str, MIDITrack]] = {}
    pillars = run_root / "pillars"
    if not pillars.exists():
        return out
    tempo = tempo_from_run_plan(run_root)
    for pid_dir in sorted(pillars.iterdir()):
        if not pid_dir.is_dir():
            continue
        pid = pid_dir.name
        out[pid] = {}
        for mid in sorted(pid_dir.glob("*.mid")):
            tracks, _ = read_midi(mid, tempo_bpm=tempo)
            if tracks:
                out[pid][mid.stem.lower()] = tracks[0]
    return out


def generate_pillar(
    base_config_dict: Dict[str, Any],
    pillar_id: str,
    bars: int,
    device: str = "auto",
    require_models: bool = False,
    seed: Optional[int] = None,
) -> Tuple[GlobalPlan, Dict[str, MIDITrack]]:
    if bars <= 0:
        raise ValueError("pillar bars must be positive")
    if seed is not None:
        random.seed(seed)
    cfg = _config_for_pillar_bars(base_config_dict, pillar_id, bars)
    plan = build_plan(cfg, device=device, require_models=require_models)
    tracks = generate_instrument_tracks(
        plan,
        cfg,
        device=device,
        humanize=False,
        require_models=require_models,
        global_seed=seed,
    )
    return plan, tracks


def regenerate_pillar_stems(
    base_config_dict: Dict[str, Any],
    pillar_id: str,
    pillar_plan_dict: Dict[str, Any],
    existing_tracks: Dict[str, MIDITrack],
    regen_labels: List[str],
    *,
    full_pillar: bool = False,
    device: str = "auto",
    require_models: bool = False,
    seed: Optional[int] = None,
) -> Tuple[Dict[str, Any], Dict[str, MIDITrack]]:
    """
    Regenerate selected parts of one pillar. regen_labels: any of
    "chords", "melody", "bass", "drums" (case-insensitive). If full_pillar,
    ignore regen_labels and run generate_pillar (new chords + all stems).

    When "chords" is included, runs build_plan (new progression) and rebuilds
    harmony from the new timeline, and always rebuilds bass on that new
    timeline (bass follows chords). Other stems are only replaced if listed.
    """
    if full_pillar:
        plan_obj = GlobalPlan.from_dict(pillar_plan_dict)
        bars = plan_obj.bars
        plan, tracks = generate_pillar(
            base_config_dict,
            pillar_id,
            bars,
            device=device,
            require_models=require_models,
            seed=seed,
        )
        return plan.to_dict(), tracks

    flags = {x.strip().lower() for x in regen_labels if x and str(x).strip()}
    if not flags:
        raise ValueError(
            "Select at least one of: chords, melody, bass, drums, or use full pillar."
        )

    plan_dict = copy.deepcopy(pillar_plan_dict)
    plan_obj = GlobalPlan.from_dict(plan_dict)
    bars = plan_obj.bars
    cfg = _config_for_pillar_bars(base_config_dict, pillar_id, bars)
    out_tracks: Dict[str, MIDITrack] = {k: v for k, v in existing_tracks.items()}

    if "chords" in flags:
        if seed is not None:
            random.seed(seed)
        plan_obj = build_plan(cfg, device=device, require_models=require_models)
        plan_dict = plan_obj.to_dict()
        h = harmony.generate_harmony(
            plan_obj, voicing=cfg.instruments.harmony.voicing or "block"
        )
        h = postprocess_track(
            h, plan_obj, cfg, "harmony", humanize=False, snap_chord_tones=False
        )
        out_tracks["harmony"] = h

    if "melody" in flags:
        if seed is not None:
            random.seed(seed + 11)
        m = melody.generate_melody(
            plan_obj, cfg, device=device, seed=seed, require_model=require_models
        )
        m = postprocess_track(
            m,
            plan_obj,
            cfg,
            "melody",
            humanize=False,
            snap_chord_tones=True,
            snap_beats=[1.0, 3.0],
        )
        out_tracks["melody"] = m

    if "bass" in flags or "chords" in flags:
        if seed is not None:
            random.seed(seed + 22)
        b = bass.generate_bass(
            plan_obj, cfg, device=device, require_model=require_models
        )
        b = postprocess_track(
            b,
            plan_obj,
            cfg,
            "bass",
            humanize=False,
            snap_chord_tones=True,
            snap_beats=[1.0, 3.0],
        )
        out_tracks["bass"] = b

    if "drums" in flags:
        if seed is not None:
            random.seed(seed + 33)
        d = drums.generate_drums(
            plan_obj, cfg, device=device, require_model=require_models
        )
        d = postprocess_track(d, plan_obj, cfg, "drums", humanize=False)
        out_tracks["drums"] = d

    return plan_dict, out_tracks


def build_spliced_song(
    base_config_dict: Dict[str, Any],
    slot_lengths: List[int],
    pillar_plans: Dict[str, Dict[str, Any]],
    pillar_tracks: Dict[str, Dict[str, MIDITrack]],
    device: str = "auto",
) -> Tuple[GlobalPlan, List[MIDITrack], Dict[str, Any]]:
    if len(slot_lengths) != 8:
        raise ValueError("slot_lengths must have 8 entries")

    gen_bars = _pillar_generation_bars(slot_lengths)
    any_pillar = next(iter(pillar_plans.values()))
    ref = GlobalPlan.from_dict(any_pillar)
    tempo = ref.tempo
    key = ref.key
    time_sig = ref.time_signature
    swing = ref.swing
    quantize = ref.quantize
    beats_per_bar = ref.get_beats_per_bar()
    quantize_ticks = ref.get_quantize_ticks()

    total_bars = sum(slot_lengths)
    if total_bars <= 0:
        raise ValueError("At least one section must have length > 0")

    stem_names = ["harmony", "drums", "bass", "melody"]
    merged_notes: Dict[str, List[Tuple[float, float, int, int]]] = {k: [] for k in stem_names}
    merged_chords: List[ChordEvent] = []
    form_sections: List[FormSection] = []
    current_bar = 1
    beat_offset = 0.0
    seen_pillar_slot: Dict[str, int] = {}

    for (slot_label, pillar_id), slot_bars in zip(SLOT_SPECS, slot_lengths):
        if slot_bars <= 0:
            continue
        if pillar_id not in pillar_tracks:
            raise ValueError(f"Missing pillar tracks for {pillar_id}")
        pillar_bars = gen_bars[pillar_id]
        if pillar_bars <= 0:
            continue

        seen_pillar_slot[pillar_id] = seen_pillar_slot.get(pillar_id, 0) + 1
        is_repeat = seen_pillar_slot[pillar_id] > 1 and pillar_id in ("verse", "prechorus", "chorus")

        for stem in stem_names:
            tr = pillar_tracks[pillar_id][stem]
            notes = tr.notes
            if slot_bars > pillar_bars:
                seg = _tile_notes_to_bars(
                    notes, pillar_bars, slot_bars, beats_per_bar, quantize_ticks
                )
            else:
                seg = _extract_notes_bars(notes, 1, slot_bars, beats_per_bar)
            if is_repeat and stem != "harmony":
                seg = _soft_vary_notes(seg, tr.is_drum, quantize_ticks)
            seg = _shift_notes(seg, beat_offset)
            merged_notes[stem].extend(seg)

        pplan = GlobalPlan.from_dict(pillar_plans[pillar_id])
        if slot_bars > pillar_bars:
            ev_slice = _tile_chord_events(
                pplan.chord_timeline, pillar_bars, slot_bars, beats_per_bar
            )
        else:
            ev_slice = _extract_chord_events_bars(
                pplan.chord_timeline, 1, slot_bars, beats_per_bar
            )
        merged_chords.extend(_merge_chord_events_fixed(ev_slice, beat_offset, beats_per_bar))

        end_bar = current_bar + slot_bars - 1
        form_sections.append(
            FormSection(name=slot_label, start_bar=current_bar, end_bar=end_bar)
        )
        current_bar = end_bar + 1
        beat_offset += slot_bars * beats_per_bar

    first_pid = next(iter(pillar_tracks))
    final_tracks: List[MIDITrack] = []
    for stem in stem_names:
        notes = sorted(merged_notes[stem], key=lambda n: n[0])
        src = pillar_tracks[first_pid][stem]
        t = MIDITrack(name=src.name, program=src.program, is_drum=src.is_drum)
        for s, e, p, v in notes:
            t.add_note(s, e, p, v)
        final_tracks.append(t)

    merged_chords.sort(key=lambda e: e.time)
    plan_out = GlobalPlan(
        tempo=tempo,
        time_signature=time_sig,
        key=key,
        bars=total_bars,
        swing=swing,
        quantize=quantize,
        form=form_sections,
        chord_timeline=merged_chords,
    )

    meta = {
        "slot_lengths": slot_lengths,
        "pillar_generation_bars": gen_bars,
        "pillar_plans": pillar_plans,
    }
    return plan_out, final_tracks, meta


def generate_full_spliced_song(
    key: str,
    tempo: int,
    slot_lengths: List[int],
    device: str = "auto",
    require_models: bool = False,
    seed: Optional[int] = None,
) -> Tuple[GlobalPlan, List[MIDITrack], Dict[str, Any], Dict[str, Any], Dict[str, Dict[str, MIDITrack]]]:
    base = base_config_dict(key, tempo)
    gen_bars = _pillar_generation_bars(slot_lengths)

    pillar_plans: Dict[str, Dict[str, Any]] = {}
    pillar_tracks: Dict[str, Dict[str, MIDITrack]] = {}

    for pid in PILLAR_ORDER:
        b = gen_bars[pid]
        if b <= 0:
            continue
        if seed is not None:
            random.seed(seed + hash(pid) % 10_000)
        plan, tracks = generate_pillar(base, pid, b, device=device, require_models=require_models, seed=seed)
        pillar_plans[pid] = plan.to_dict()
        pillar_tracks[pid] = tracks

    plan_out, final_tracks, meta = build_spliced_song(
        base, slot_lengths, pillar_plans, pillar_tracks, device=device
    )
    meta["base_config"] = base
    return plan_out, final_tracks, meta, base, pillar_tracks


def reroll_pillar_and_resplice(
    base_config_dict: Dict[str, Any],
    slot_lengths: List[int],
    pillar_plans: Dict[str, Dict[str, Any]],
    pillar_tracks: Dict[str, Dict[str, MIDITrack]],
    pillar_to_reroll: str,
    device: str = "auto",
    require_models: bool = False,
    seed: Optional[int] = None,
) -> Tuple[GlobalPlan, List[MIDITrack], Dict[str, Any], Dict[str, Dict[str, MIDITrack]]]:
    gen_bars = _pillar_generation_bars(slot_lengths)
    b = gen_bars.get(pillar_to_reroll, 0)
    if b <= 0:
        raise ValueError(
            f"Cannot reroll {pillar_to_reroll}: that pillar has 0 bars (all related slots are 0)."
        )
    plan, tracks = generate_pillar(
        base_config_dict,
        pillar_to_reroll,
        b,
        device=device,
        require_models=require_models,
        seed=seed,
    )
    new_plans = dict(pillar_plans)
    new_tracks = dict(pillar_tracks)
    new_plans[pillar_to_reroll] = plan.to_dict()
    new_tracks[pillar_to_reroll] = tracks
    plan_out, final_tracks, meta = build_spliced_song(
        base_config_dict, slot_lengths, new_plans, new_tracks, device=device
    )
    meta["base_config"] = base_config_dict
    meta["pillar_plans"] = new_plans
    return plan_out, final_tracks, meta, new_tracks
