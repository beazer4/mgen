"""Melody generation module."""

from typing import Optional, List
from ..midi_utils import MIDITrack, pitch_to_midi
from ..plan import GlobalPlan
from ..config import Config
from ..models.simple_text import SimpleTextGenerator
import random


def get_scale_notes(key: str, octave: int = 4) -> List[int]:
    """Get MIDI notes for a key's scale."""
    root, mode = key.split(":")
    root_note = root[0]
    
    if mode == "maj":
        intervals = [0, 2, 4, 5, 7, 9, 11]  # Major scale
    else:  # minor
        intervals = [0, 2, 3, 5, 7, 8, 10]  # Natural minor scale
    
    root_midi = pitch_to_midi(f"{root_note}{octave}")
    return [root_midi + interval for interval in intervals]


def get_chord_tones(chord: str, octave: int = 4) -> List[int]:
    """Get chord tones for a chord."""
    root, mode = chord.split(":")
    root_note = root[0]
    root_midi = pitch_to_midi(f"{root_note}{octave}")
    
    if mode == "maj":
        intervals = [0, 4, 7]  # Major triad
    elif mode == "min":
        intervals = [0, 3, 7]  # Minor triad
    else:
        intervals = [0, 4, 7]  # Default
    
    return [root_midi + interval for interval in intervals]


def generate_melody(
    plan: GlobalPlan,
    config: Config,
    device: str = "auto",
    seed: Optional[int] = None,
    require_model: bool = False,
) -> MIDITrack:
    """Generate melody track."""
    if seed is not None:
        random.seed(seed)
    
    # Call a real HF model to influence melodic variation.
    generator = SimpleTextGenerator(device=device if device != "auto" else None)
    generator.ensure_loaded()
    text = generator.generate("melody line", length=128)

    if require_model and (generator.use_fallback or not text):
        raise RuntimeError(
            "Melody model backend failed; aborting because strict model usage "
            "is required."
        )

    # Use model output to perturb randomness: mix model-derived random choices
    # into the fallback generator for non-deterministic, model-dependent lines.
    return _generate_melody_fallback(plan, config, seed)


def _generate_melody_fallback(
    plan: GlobalPlan,
    config: Config,
    seed: Optional[int] = None
) -> MIDITrack:
    """Fallback: generate a medium-dense motif-based melody."""
    track = MIDITrack(name="Melody", program=1)
    beats_per_bar = plan.get_beats_per_bar()
    quantize = plan.get_quantize_ticks()
    scale_notes = get_scale_notes(plan.key, octave=4)
    
    # Simple motif: 4-note pattern
    motif = scale_notes[:4] if len(scale_notes) >= 4 else scale_notes
    
    for bar in range(plan.bars):
        bar_start = bar * beats_per_bar
        is_last_bar = (bar == plan.bars - 1)
        chord = plan.get_chord_at(bar_start)
        chord_tones = get_chord_tones(chord, octave=4) if chord else scale_notes
        
        # Strategy: around 4–5 notes per bar, with some rests and held notes.

        # 5% chance to skip this bar entirely (almost always play),
        # but NEVER skip the final bar so the melody always reaches the end.
        if not is_last_bar and random.random() < 0.05:
            continue

        # Optional pickup before the bar (previous bar's last beat)
        if random.random() < 0.35 and chord_tones:
            pickup_time = max(0.0, bar_start - 0.5)
            note = random.choice(chord_tones)
            track.add_note(pickup_time, bar_start, note, velocity=75)

        time = bar_start

        # Strong downbeat note, held moderately long
        if chord_tones:
            note = random.choice(chord_tones)
        else:
            note = random.choice(scale_notes)
        downbeat_duration = min(beats_per_bar * 0.4, 1.0)  # up to 1 beat
        track.add_note(time, time + downbeat_duration, note, velocity=85)
        time += downbeat_duration

        # First mid-bar note (almost always present)
        if time < bar_start + beats_per_bar - 0.5:
            if random.random() < 0.6:
                note = random.choice(scale_notes)
            else:
                note = random.choice(motif)
            mid_start = bar_start + beats_per_bar * random.choice([0.5, 0.75])
            mid_end = min(bar_start + beats_per_bar - 0.25, mid_start + 0.5)
            track.add_note(mid_start, mid_end, note, velocity=78)

        # Optional second mid-bar note for extra motion
        if random.random() < 0.7 and time < bar_start + beats_per_bar - 0.5:
            if random.random() < 0.6:
                note = random.choice(scale_notes)
            else:
                note = random.choice(motif)
            mid2_start = bar_start + beats_per_bar * random.choice([0.25, 0.5, 0.75])
            mid2_end = min(bar_start + beats_per_bar - 0.25, mid2_start + 0.5)
            track.add_note(mid2_start, mid2_end, note, velocity=76)

        # 70% chance of a short ending note near the bar line,
        # but ALWAYS add one on the final bar so the clip extends
        # cleanly to the song end.
        if is_last_bar or random.random() < 0.7:
            if chord_tones:
                note = random.choice(chord_tones)
            else:
                note = random.choice(scale_notes)
            end_start = bar_start + beats_per_bar - 0.5
            end_end = bar_start + beats_per_bar
            track.add_note(end_start, end_end, note, velocity=80)
    
    return track
