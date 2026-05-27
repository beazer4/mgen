"""MIDI utilities for reading/writing and conversion."""

import json
import pretty_midi
import mido
from typing import List, Tuple, Optional
from pathlib import Path


class MIDITrack:
    """Represents a MIDI track with notes."""
    
    def __init__(self, name: str, program: int = 0, is_drum: bool = False):
        self.name = name
        self.program = program
        self.is_drum = is_drum
        self.notes: List[Tuple[float, float, int, int]] = []  # (start, end, pitch, velocity)
    
    def add_note(self, start: float, end: float, pitch: int, velocity: int = 64):
        """Add a note. Times in beats."""
        self.notes.append((start, end, pitch, velocity))
    
    def clear(self):
        """Clear all notes."""
        self.notes = []


def beats_to_seconds(beats: float, tempo: int) -> float:
    """Convert beats to seconds at given tempo."""
    beats_per_second = tempo / 60.0
    return beats / beats_per_second


def seconds_to_ticks(seconds: float, ticks_per_beat: int = 480) -> int:
    """Convert seconds to MIDI ticks."""
    return int(seconds * ticks_per_beat)


def beats_to_ticks(beats: float, tempo: int, ticks_per_beat: int = 480) -> int:
    """Convert beats directly to MIDI ticks."""
    seconds = beats_to_seconds(beats, tempo)
    return seconds_to_ticks(seconds, ticks_per_beat)


def pitch_to_midi(note: str) -> int:
    """Convert note name (e.g., 'C4', 'A#3') to MIDI number."""
    note = note.strip().upper()
    if len(note) < 2:
        raise ValueError(f"Invalid note format: {note}")
    
    # Parse note name
    note_name = note[0]
    if len(note) > 2 and note[1] in ['#', 'B']:
        note_name += note[1]
        octave = int(note[2:])
    else:
        octave = int(note[1:])
    
    # Map note name to semitone offset from C
    note_map = {
        'C': 0, 'C#': 1, 'DB': 1,
        'D': 2, 'D#': 3, 'EB': 3,
        'E': 4,
        'F': 5, 'F#': 6, 'GB': 6,
        'G': 7, 'G#': 8, 'AB': 8,
        'A': 9, 'A#': 10, 'BB': 10,
        'B': 11
    }
    
    if note_name not in note_map:
        raise ValueError(f"Invalid note name: {note_name}")
    
    return (octave + 1) * 12 + note_map[note_name]


def midi_to_pitch(midi_num: int) -> str:
    """Convert MIDI number to note name."""
    octave = (midi_num // 12) - 1
    note_num = midi_num % 12
    note_names = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
    return f"{note_names[note_num]}{octave}"


def tempo_from_run_plan(run_dir: Path) -> int:
    """BPM from runs/<id>/plan.json when present (matches write_midi initial_tempo)."""
    plan_path = run_dir / "plan.json"
    if not plan_path.exists():
        return 120
    try:
        with open(plan_path) as f:
            data = json.load(f)
        return int(data.get("tempo", 120))
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return 120


def write_midi(tracks: List[MIDITrack], tempo: int, output_path: Path, ticks_per_beat: int = 480):
    """Write multiple tracks to a MIDI file."""
    midi = pretty_midi.PrettyMIDI(initial_tempo=tempo)
    
    for track_data in tracks:
        pm_track = pretty_midi.Instrument(
            program=track_data.program,
            is_drum=track_data.is_drum,
            name=track_data.name
        )
        
        for start, end, pitch, velocity in track_data.notes:
            start_sec = beats_to_seconds(start, tempo)
            end_sec = beats_to_seconds(end, tempo)
            note = pretty_midi.Note(
                velocity=velocity,
                pitch=pitch,
                start=start_sec,
                end=end_sec
            )
            pm_track.notes.append(note)
        
        midi.instruments.append(pm_track)
    
    midi.write(str(output_path))


def read_midi(input_path: Path, tempo_bpm: Optional[int] = None) -> Tuple[List[MIDITrack], int]:
    """
    Read a MIDI file and return tracks and tempo used for beat conversion.

    If tempo_bpm is set, use it when converting seconds → beats. This must match
    the tempo used to write the file (e.g. our write_midi). Otherwise
    estimate_tempo() is used and is often wrong for short stems, which breaks
    timing when re-writing or previewing.
    """
    midi = pretty_midi.PrettyMIDI(str(input_path))
    if tempo_bpm is not None and tempo_bpm > 0:
        tempo = int(tempo_bpm)
    else:
        try:
            tempo = int(midi.estimate_tempo())
        except ValueError:
            # Fewer than two notes (e.g. single harmony stem); use default
            tempo = 120
    tracks = []
    for instrument in midi.instruments:
        track = MIDITrack(
            name=instrument.name or "Untitled",
            program=instrument.program,
            is_drum=instrument.is_drum
        )

        for note in instrument.notes:
            # Convert seconds back to beats at `tempo`
            start_beats = (note.start * tempo) / 60.0
            end_beats = (note.end * tempo) / 60.0
            track.add_note(start_beats, end_beats, note.pitch, note.velocity)

        tracks.append(track)

    return tracks, tempo


def beats_to_bar(beat: float, beats_per_bar: float) -> int:
    """0-based bar index containing this beat."""
    return int(beat // beats_per_bar)


def splice_region(
    track: MIDITrack,
    start_bar: int,
    end_bar: int,
    beats_per_bar: float,
    new_notes: List[Tuple[float, float, int, int]],
    quantize_ticks: float = 0.25,
) -> MIDITrack:
    """
    Replace notes in [start_bar, end_bar] (1-based inclusive) with new_notes.
    new_notes are in bar-relative times (0 = start of first bar of region).
    Returns a new MIDITrack. Trims overlapping notes at boundaries.
    """
    start_beat = (start_bar - 1) * beats_per_bar
    end_beat = end_bar * beats_per_bar
    region_len = end_beat - start_beat

    out = MIDITrack(name=track.name, program=track.program, is_drum=track.is_drum)
    for start, end, pitch, vel in track.notes:
        if start >= end_beat or end <= start_beat:
            out.add_note(start, end, pitch, vel)
            continue
        # Trim or drop overlapping at boundaries
        if start < start_beat and end > start_beat:
            end = min(end, start_beat)
            if end > start:
                out.add_note(start, end, pitch, vel)
        elif start < end_beat and end > end_beat:
            start = max(start, end_beat)
            if end > start:
                out.add_note(start, end, pitch, vel)
        # else note fully inside region -> drop (replaced by new_notes)

    for start, end, pitch, vel in new_notes:
        if start >= region_len:
            continue
        abs_start = start_beat + start
        abs_end = min(start_beat + end, end_beat)
        if abs_end <= abs_start:
            abs_end = abs_start + quantize_ticks
        out.add_note(abs_start, abs_end, pitch, vel)

    out.notes.sort(key=lambda n: n[0])
    return out
