"""Harmony voicing module - deterministic chord voicing."""

from typing import List, Tuple
from ..midi_utils import MIDITrack, pitch_to_midi
from ..plan import GlobalPlan


def get_chord_notes(chord: str, octave: int = 4) -> List[int]:
    """Get MIDI note numbers for a chord."""
    root, mode = chord.split(":")
    root_note = root[0]
    root_midi = pitch_to_midi(f"{root_note}{octave}")
    
    if mode == "maj":
        intervals = [0, 4, 7]  # Major triad
    elif mode == "min":
        intervals = [0, 3, 7]  # Minor triad
    elif mode == "dim":
        intervals = [0, 3, 6]  # Diminished
    elif mode == "aug":
        intervals = [0, 4, 8]  # Augmented
    else:
        intervals = [0, 4, 7]  # Default to major
    
    return [root_midi + interval for interval in intervals]


def generate_harmony(plan: GlobalPlan, voicing: str = "block") -> MIDITrack:
    """Generate harmony track from chord timeline."""
    track = MIDITrack(name="Harmony", program=0)
    beats_per_bar = plan.get_beats_per_bar()
    
    for event in plan.chord_timeline:
        start_time = event.time
        # Find next chord or end of song
        next_event = None
        for e in plan.chord_timeline:
            if e.time > start_time:
                next_event = e
                break
        
        if next_event:
            end_time = next_event.time
        else:
            end_time = plan.bars * beats_per_bar
        
        # Get chord notes
        chord_notes = get_chord_notes(event.chord, octave=4)

        # For this project we want all chord tones to start exactly on the beat,
        # with no staggered/arpeggiated offsets, regardless of voicing label.
        # This keeps the harmony tight and avoids the "uncanny" slightly-late notes.
        for note in chord_notes:
            track.add_note(start_time, end_time, note, velocity=80)
    
    return track
