"""Post-processing utilities: quantization, swing, humanization, range constraints."""

from typing import List, Tuple, Optional
from .midi_utils import MIDITrack, pitch_to_midi
from .plan import GlobalPlan
from .config import Config
import random


def quantize_time(time: float, quantize_ticks: float) -> float:
    """Quantize time to nearest grid."""
    return round(time / quantize_ticks) * quantize_ticks


def apply_swing(time: float, beat: float, swing: float, quantize_ticks: float) -> float:
    """Apply swing to off-beat notes."""
    if swing == 0.0:
        return time
    
    # Swing affects 8th notes: first 8th stays, second 8th is delayed
    beat_in_bar = beat % 1.0
    if 0.25 <= beat_in_bar < 0.5 or 0.75 <= beat_in_bar < 1.0:
        # This is an off-beat 8th note
        swing_offset = swing * quantize_ticks * 0.5
        return time + swing_offset
    
    return time


def clamp_pitch(pitch: int, min_pitch: Optional[int], max_pitch: Optional[int]) -> int:
    """Clamp pitch to range."""
    if min_pitch is not None and pitch < min_pitch:
        return min_pitch
    if max_pitch is not None and pitch > max_pitch:
        return max_pitch
    return pitch


def snap_to_chord_tone(
    pitch: int,
    chord: Optional[str],
    plan: GlobalPlan,
    octave: int = 4
) -> int:
    """Snap pitch to nearest chord tone."""
    if not chord:
        return pitch
    
    from .instruments.harmony import get_chord_notes
    chord_notes = get_chord_notes(chord, octave=octave)
    
    # Find nearest chord tone
    nearest = min(chord_notes, key=lambda n: abs(n - pitch))
    return nearest


def humanize_timing(time: float, amount: float = 0.02) -> float:
    """Add small random timing variation."""
    offset = random.uniform(-amount, amount)
    return time + offset


def normalize_velocity(velocity: int, min_vel: int = 60, max_vel: int = 100) -> int:
    """Normalize velocity to range."""
    if velocity < min_vel:
        return min_vel
    if velocity > max_vel:
        return max_vel
    return velocity


def limit_density(notes: List[Tuple[float, float, int, int]], max_per_beat: int = 4) -> List[Tuple[float, float, int, int]]:
    """Limit note density per beat."""
    # Group notes by beat
    beat_groups = {}
    for start, end, pitch, vel in notes:
        beat = int(start)
        if beat not in beat_groups:
            beat_groups[beat] = []
        beat_groups[beat].append((start, end, pitch, vel))
    
    # Limit each group
    result = []
    for beat, group_notes in beat_groups.items():
        if len(group_notes) <= max_per_beat:
            result.extend(group_notes)
        else:
            # Keep the longest notes
            sorted_notes = sorted(group_notes, key=lambda n: n[1] - n[0], reverse=True)
            result.extend(sorted_notes[:max_per_beat])
    
    return sorted(result, key=lambda n: n[0])


def postprocess_track(
    track: MIDITrack,
    plan: GlobalPlan,
    config: Config,
    instrument_name: str,
    humanize: bool = False,
    snap_chord_tones: bool = False,
    snap_beats: List[float] = None
) -> MIDITrack:
    """Apply all post-processing to a track."""
    if snap_beats is None:
        snap_beats = [1.0, 3.0]  # Default: beats 1 and 3
    
    quantize_ticks = plan.get_quantize_ticks()
    beats_per_bar = plan.get_beats_per_bar()
    
    # Get pitch range from config
    min_pitch = None
    max_pitch = None
    inst_config = getattr(config.instruments, instrument_name, None)
    if inst_config and inst_config.range:
        min_pitch = pitch_to_midi(inst_config.range[0])
        max_pitch = pitch_to_midi(inst_config.range[1])
    
    processed_notes = []
    song_end = plan.bars * beats_per_bar
    
    for start, end, pitch, velocity in track.notes:
        # Quantize start time
        quantized_start = quantize_time(start, quantize_ticks)
        
        # Apply swing
        beat_in_bar = quantized_start % beats_per_bar
        swung_start = apply_swing(quantized_start, beat_in_bar, plan.swing, quantize_ticks)
        
        # Humanize timing
        if humanize:
            swung_start = humanize_timing(swung_start, amount=quantize_ticks * 0.1)
        
        # Quantize end time
        quantized_end = quantize_time(end, quantize_ticks)
        duration = quantized_end - quantized_start
        if duration < quantize_ticks:
            duration = quantize_ticks
        
        # Clamp pitch range
        processed_pitch = clamp_pitch(pitch, min_pitch, max_pitch)
        
        # Snap to chord tones on strong beats
        if snap_chord_tones and not track.is_drum:
            beat_in_bar = swung_start % beats_per_bar
            if any(abs(beat_in_bar - snap_beat) < 0.1 for snap_beat in snap_beats):
                chord = plan.get_chord_at(swung_start)
                octave = (processed_pitch // 12) - 1
                processed_pitch = snap_to_chord_tone(processed_pitch, chord, plan, octave)
        
        # Clamp note to song length
        abs_start = max(0.0, swung_start)
        abs_end = min(swung_start + duration, song_end)
        if abs_end <= abs_start:
            continue

        # Normalize velocity
        processed_velocity = normalize_velocity(velocity)
        
        processed_notes.append((abs_start, abs_end, processed_pitch, processed_velocity))
    
    # Limit density
    processed_notes = limit_density(processed_notes, max_per_beat=4)
    
    # Create new track
    new_track = MIDITrack(name=track.name, program=track.program, is_drum=track.is_drum)
    for start, end, pitch, vel in processed_notes:
        new_track.add_note(start, end, pitch, vel)
    
    return new_track
