"""Post-processing utilities: quantization, swing, humanization, range constraints."""

from typing import Dict, List, Tuple, Optional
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


def _replace_notes_in_span(
    notes: List[Tuple[float, float, int, int]],
    span_start: float,
    span_end: float,
    replacement_notes: List[Tuple[float, float, int, int]],
) -> List[Tuple[float, float, int, int]]:
    """Replace notes in [span_start, span_end) and trim boundary overlaps."""
    out: List[Tuple[float, float, int, int]] = []
    for start, end, pitch, vel in notes:
        # No overlap: keep as-is.
        if end <= span_start or start >= span_end:
            out.append((start, end, pitch, vel))
            continue

        # Keep left side if note crosses span start.
        if start < span_start:
            left_end = min(end, span_start)
            if left_end > start:
                out.append((start, left_end, pitch, vel))

        # Keep right side if note crosses span end.
        if end > span_end:
            right_start = max(start, span_end)
            if end > right_start:
                out.append((right_start, end, pitch, vel))

    out.extend(replacement_notes)
    return sorted(out, key=lambda n: n[0])


def _apply_soft_section_repeats(
    notes: List[Tuple[float, float, int, int]],
    plan: GlobalPlan,
    quantize_ticks: float,
    is_drum: bool,
    min_pitch: Optional[int],
    max_pitch: Optional[int],
) -> List[Tuple[float, float, int, int]]:
    """
    For repeated section names, reuse the first occurrence's material with
    slight variation (timing/velocity and subtle pitch movement for pitched parts).
    """
    if not plan.form:
        return notes

    beats_per_bar = plan.get_beats_per_bar()
    first_occurrence: Dict[str, Tuple[float, float]] = {}
    result = list(notes)

    for section in plan.form:
        sec_start = (section.start_bar - 1) * beats_per_bar
        sec_end = section.end_bar * beats_per_bar
        sec_len = sec_end - sec_start

        if section.name not in first_occurrence:
            first_occurrence[section.name] = (sec_start, sec_end)
            continue

        src_start, src_end = first_occurrence[section.name]
        src_len = src_end - src_start
        if abs(src_len - sec_len) > 1e-6:
            # If lengths differ, skip repeating to avoid awkward truncation.
            continue

        src_notes = [n for n in result if n[0] < src_end and n[1] > src_start]
        if not src_notes:
            continue

        varied: List[Tuple[float, float, int, int]] = []
        for start, end, pitch, vel in src_notes:
            rel_start = max(start, src_start) - src_start
            rel_end = min(end, src_end) - src_start
            duration = max(quantize_ticks, rel_end - rel_start)

            # Keep section identity while adding small variation.
            if random.random() < 0.1:
                continue  # occasional dropped note

            shift = random.choice([-1, 0, 0, 0, 1]) * quantize_ticks
            new_rel_start = min(max(0.0, rel_start + shift), max(0.0, sec_len - quantize_ticks))
            new_rel_end = min(sec_len, new_rel_start + duration)
            if new_rel_end <= new_rel_start:
                new_rel_end = min(sec_len, new_rel_start + quantize_ticks)
            if new_rel_end <= new_rel_start:
                continue

            new_pitch = pitch
            if not is_drum and random.random() < 0.35:
                new_pitch += random.choice([-2, -1, 1, 2])
                if min_pitch is not None:
                    new_pitch = max(min_pitch, new_pitch)
                if max_pitch is not None:
                    new_pitch = min(max_pitch, new_pitch)

            new_vel = max(45, min(120, vel + random.randint(-7, 7)))

            varied.append((sec_start + new_rel_start, sec_start + new_rel_end, new_pitch, new_vel))

        if varied:
            result = _replace_notes_in_span(result, sec_start, sec_end, varied)

    return result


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

    # Soft-repeat repeated form sections (e.g. Verse/Chorus reappear with variation).
    processed_notes = _apply_soft_section_repeats(
        notes=processed_notes,
        plan=plan,
        quantize_ticks=quantize_ticks,
        is_drum=track.is_drum,
        min_pitch=min_pitch,
        max_pitch=max_pitch,
    )
    
    # Create new track
    new_track = MIDITrack(name=track.name, program=track.program, is_drum=track.is_drum)
    for start, end, pitch, vel in processed_notes:
        new_track.add_note(start, end, pitch, vel)
    
    return new_track
