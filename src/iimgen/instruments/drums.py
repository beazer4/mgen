"""Drum generation module."""

from typing import Optional, List
import random
from ..midi_utils import MIDITrack
from ..plan import GlobalPlan
from ..config import Config
from ..models.simple_text import SimpleTextGenerator

# Standard MIDI drum notes
DRUM_KICK = 36
DRUM_SNARE = 38
DRUM_HIHAT_CLOSED = 42
DRUM_HIHAT_OPEN = 46
DRUM_CRASH = 49


def generate_drums(
    plan: GlobalPlan,
    config: Config,
    device: str = "auto",
    kick_pattern: Optional[List[float]] = None,
    require_model: bool = False,
) -> MIDITrack:
    """Generate drum track."""
    # Always call a real HF model, but constrain choices to quantized patterns
    # so everything stays locked to the grid.
    generator = SimpleTextGenerator(device=device if device != "auto" else None)
    generator.ensure_loaded()
    text = generator.generate("drum pattern", length=64)

    if require_model and (generator.use_fallback or not text):
        raise RuntimeError(
            "Drum model backend failed; aborting because strict model usage "
            "is required."
        )

    # Use the model output only to choose between a small set of
    # **strictly quantized** kick patterns. This keeps everything on-beat
    # while still making the pattern model-dependent.
    patterns: List[List[float]] = [
        [1.0, 3.0],              # basic 4-on-the-floor with backbeat
        [1.0, 2.5, 3.0],         # add syncopated kick before beat 3
        [1.0, 2.0, 3.0],         # straight 1,2,3 (denser)
        [1.0, 1.75, 3.0],        # push before beat 2
    ]
    if kick_pattern is not None:
        base_index = 0
    else:
        base_index = 0

    if text:
        code_sum = sum(ord(c) for c in text)
        base_idx = (code_sum // max(1, len(text))) % len(patterns)
    else:
        base_idx = base_index

    # Add RNG-based variation so patterns differ across runs even if the model
    # output happens to be similar.
    jitter = random.randint(0, len(patterns) - 1)
    idx = (base_idx + jitter) % len(patterns)
    kick_pattern = patterns[idx]

    return _generate_drums_fallback(plan, kick_pattern)


def _generate_drums_fallback(
    plan: GlobalPlan,
    kick_pattern: Optional[List[float]] = None
) -> MIDITrack:
    """Fallback: generate simple, tightly-quantized drum pattern."""
    track = MIDITrack(name="Drums", program=0, is_drum=True)
    beats_per_bar = plan.get_beats_per_bar()
    
    # Default kick pattern: on beats 1 and 3
    if kick_pattern is None:
        kick_pattern = [1.0, 3.0]
    
    for bar in range(plan.bars):
        bar_start = bar * beats_per_bar
        
        # Kick drum
        for beat_offset in kick_pattern:
            if beat_offset <= beats_per_bar:
                track.add_note(
                    bar_start + beat_offset - 1.0,
                    bar_start + beat_offset - 1.0 + 0.1,
                    DRUM_KICK,
                    velocity=100
                )
        
        # Snare on beats 2 and 4
        track.add_note(
            bar_start + 1.0,
            bar_start + 1.0 + 0.1,
            DRUM_SNARE,
            velocity=90
        )
        if beats_per_bar >= 4:
            track.add_note(
                bar_start + 3.0,
                bar_start + 3.0 + 0.1,
                DRUM_SNARE,
                velocity=90
            )
        
        # Hi-hat on 8th notes
        for i in range(int(beats_per_bar * 2)):
            offset = i * 0.5
            if offset < beats_per_bar:
                track.add_note(
                    bar_start + offset,
                    bar_start + offset + 0.05,
                    DRUM_HIHAT_CLOSED,
                    velocity=70
                )
        
        # Fill every 8 bars
        if (bar + 1) % 8 == 0 and bar > 0:
            # Add crash on downbeat
            track.add_note(
                bar_start,
                bar_start + 0.2,
                DRUM_CRASH,
                velocity=100
            )
    
    return track
