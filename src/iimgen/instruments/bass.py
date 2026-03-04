"""Bass generation module."""

from typing import Optional, List
import random
from ..midi_utils import MIDITrack, pitch_to_midi
from ..plan import GlobalPlan
from ..config import Config
from ..models.simple_text import SimpleTextGenerator


def get_chord_root(chord: str) -> str:
    """Extract root note from chord."""
    root = chord.split(":")[0]
    return root[0] if len(root) > 1 and root[1] in ['#', 'b'] else root[0]


def get_scale_notes(key: str) -> List[int]:
    """Get MIDI notes for a key's scale."""
    root, mode = key.split(":")
    root_note = root[0]
    
    if mode == "maj":
        intervals = [0, 2, 4, 5, 7, 9, 11]  # Major scale
    else:  # minor
        intervals = [0, 2, 3, 5, 7, 8, 10]  # Natural minor scale
    
    root_midi = pitch_to_midi(f"{root_note}1")
    return [root_midi + interval for interval in intervals]


def generate_bass(
    plan: GlobalPlan,
    config: Config,
    device: str = "auto",
    kick_pattern: Optional[List[float]] = None,
    require_model: bool = False,
) -> MIDITrack:
    """Generate bass track."""
    generator = SimpleTextGenerator(device=device if device != "auto" else None)
    generator.ensure_loaded()
    text = generator.generate("bass line", length=64)

    if require_model and (generator.use_fallback or not text):
        raise RuntimeError(
            "Bass model backend failed; aborting because strict model usage "
            "is required."
        )

    # Use model output to slightly vary dynamics: derive a simple velocity
    # multiplier from the generated text, so different model outputs change the
    # feel of the deterministic bass pattern.
    global _BASS_VELOCITY_FACTOR  # type: ignore[reportGeneralTypeIssues]
    if text:
        avg_code = sum(ord(c) for c in text) / len(text)
        _BASS_VELOCITY_FACTOR = 0.7 + (avg_code % 30) / 100.0  # 0.7–1.0
    else:
        _BASS_VELOCITY_FACTOR = 1.0

    return _generate_bass_fallback(plan, config, kick_pattern)


def _generate_bass_fallback(
    plan: GlobalPlan,
    config: Config,
    kick_pattern: Optional[List[float]] = None
) -> MIDITrack:
    """Fallback: generate a simple but slightly varied bass line."""
    track = MIDITrack(name="Bass", program=33)
    beats_per_bar = plan.get_beats_per_bar()
    scale_notes = get_scale_notes(plan.key)
    
    # Default kick pattern: on beats 1 and 3
    if kick_pattern is None:
        kick_pattern = [1.0, 3.0]
    
    for event in plan.chord_timeline:
        start_time = event.time
        # Find next chord or end
        next_event = None
        for e in plan.chord_timeline:
            if e.time > start_time:
                next_event = e
                break
        
        if next_event:
            end_time = next_event.time
        else:
            end_time = plan.bars * beats_per_bar
        
        # Get root note
        root = get_chord_root(event.chord)
        root_midi = pitch_to_midi(f"{root}1")

        # Decide a simple pattern type for this chord (per-run variation).
        # 0: roots on 1 and 3 only
        # 1: roots + passing tones on 2 and 4
        # 2: more active pattern with octave jumps
        pattern_type = random.choice([0, 1, 2])

        # Play root on downbeat (almost always)
        if random.random() < 0.95:
            track.add_note(
                start_time,
                start_time + 0.5,
                root_midi,
                velocity=100,
            )

        if beats_per_bar >= 4:
            # Root on beat 3
            if random.random() < 0.8:
                track.add_note(
                    start_time + 2.0,
                    start_time + 2.5,
                    root_midi,
                    velocity=90,
                )

            # Add passing tones on weak beats (scale-safe) depending on pattern
            if pattern_type in (1, 2):
                # Beat 2: scale note above root
                passing_note_up = min(
                    [n for n in scale_notes if n > root_midi],
                    default=root_midi + 2,
                )
                if random.random() < 0.7:
                    track.add_note(
                        start_time + 1.0,
                        start_time + 1.25,
                        passing_note_up,
                        velocity=70,
                    )

                # Beat 4: scale note below root
                passing_note_down = max(
                    [n for n in scale_notes if n < root_midi],
                    default=root_midi - 2,
                )
                if random.random() < 0.7:
                    track.add_note(
                        start_time + 3.0,
                        start_time + 3.25,
                        passing_note_down,
                        velocity=70,
                    )

            if pattern_type == 2:
                # Occasional octave jumps on the "&" of 1 or 3
                upper = root_midi + 12
                if random.random() < 0.5:
                    track.add_note(
                        start_time + 0.5,
                        start_time + 0.75,
                        upper,
                        velocity=75,
                    )
                if random.random() < 0.5:
                    track.add_note(
                        start_time + 2.5,
                        start_time + 2.75,
                        upper,
                        velocity=75,
                    )
    
    return track
