"""Evaluation script for generated MIDI files."""

import json
from pathlib import Path
from typing import Dict, List, Any
from .midi_utils import read_midi, pitch_to_midi
from .plan import GlobalPlan


def check_pitch_range(track, min_pitch: int, max_pitch: int) -> Dict[str, Any]:
    """Check if all pitches are within range."""
    violations = []
    for start, end, pitch, vel in track.notes:
        if pitch < min_pitch or pitch > max_pitch:
            violations.append({
                "time": start,
                "pitch": pitch,
                "expected_range": [min_pitch, max_pitch]
            })
    
    return {
        "violations": violations,
        "count": len(violations),
        "passed": len(violations) == 0
    }


def check_quantization(track, quantize_ticks: float, tolerance: float = 0.01) -> Dict[str, Any]:
    """Check if notes are quantized to grid."""
    off_grid = []
    for start, end, pitch, vel in track.notes:
        quantized = round(start / quantize_ticks) * quantize_ticks
        if abs(start - quantized) > tolerance:
            off_grid.append({
                "time": start,
                "expected": quantized,
                "offset": start - quantized
            })
    
    return {
        "off_grid": off_grid,
        "count": len(off_grid),
        "passed": len(off_grid) == 0
    }


def check_note_density(track, max_per_beat: int = 4) -> Dict[str, Any]:
    """Check note density per beat."""
    beat_counts = {}
    for start, end, pitch, vel in track.notes:
        beat = int(start)
        beat_counts[beat] = beat_counts.get(beat, 0) + 1
    
    violations = []
    for beat, count in beat_counts.items():
        if count > max_per_beat:
            violations.append({
                "beat": beat,
                "count": count,
                "max_allowed": max_per_beat
            })
    
    return {
        "violations": violations,
        "max_density": max(beat_counts.values()) if beat_counts else 0,
        "passed": len(violations) == 0
    }


def check_chord_tone_adherence(
    track,
    plan: GlobalPlan,
    snap_beats: List[float] = None
) -> Dict[str, Any]:
    """Check if notes on strong beats are chord tones."""
    if snap_beats is None:
        snap_beats = [1.0, 3.0]
    
    if track.is_drum:
        return {"skipped": True, "reason": "Drum track"}
    
    from .instruments.harmony import get_chord_notes
    beats_per_bar = plan.get_beats_per_bar()
    
    violations = []
    for start, end, pitch, vel in track.notes:
        beat_in_bar = start % beats_per_bar
        # Check if this is a strong beat
        if any(abs(beat_in_bar - snap_beat) < 0.1 for snap_beat in snap_beats):
            chord = plan.get_chord_at(start)
            if chord:
                chord_notes = get_chord_notes(chord, octave=(pitch // 12) - 1)
                # Check multiple octaves
                chord_notes_all = []
                for oct_offset in [-1, 0, 1]:
                    chord_notes_all.extend([n + oct_offset * 12 for n in chord_notes])
                
                if pitch not in chord_notes_all:
                    violations.append({
                        "time": start,
                        "pitch": pitch,
                        "chord": chord,
                        "expected_chord_tones": chord_notes
                    })
    
    return {
        "violations": violations,
        "count": len(violations),
        "passed": len(violations) == 0
    }


def evaluate_midi(
    midi_path: Path,
    plan: Optional[GlobalPlan] = None,
    config: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """Evaluate a MIDI file."""
    tracks, tempo = read_midi(midi_path)
    
    results = {
        "file": str(midi_path),
        "tempo": tempo,
        "num_tracks": len(tracks),
        "tracks": {}
    }
    
    for track in tracks:
        track_results = {
            "name": track.name,
            "num_notes": len(track.notes),
            "is_drum": track.is_drum
        }
        
        if track.notes:
            pitches = [p for _, _, p, _ in track.notes]
            track_results["pitch_range"] = [min(pitches), max(pitches)]
            track_results["avg_velocity"] = sum(v for _, _, _, v in track.notes) / len(track.notes)
        
        # Check quantization (if plan provided)
        if plan:
            quantize_result = check_quantization(track, plan.get_quantize_ticks())
            track_results["quantization"] = quantize_result
        
        # Check note density
        density_result = check_note_density(track, max_per_beat=4)
        track_results["density"] = density_result
        
        # Check chord tone adherence (if plan provided and not drums)
        if plan and not track.is_drum:
            chord_result = check_chord_tone_adherence(track, plan)
            track_results["chord_tone_adherence"] = chord_result
        
        # Check pitch range (if config provided)
        if config and not track.is_drum:
            inst_name = track.name.lower()
            if inst_name in config.get("instruments", {}):
                inst_config = config["instruments"][inst_name]
                if inst_config.get("range"):
                    min_pitch = pitch_to_midi(inst_config["range"][0])
                    max_pitch = pitch_to_midi(inst_config["range"][1])
                    range_result = check_pitch_range(track, min_pitch, max_pitch)
                    track_results["pitch_range_check"] = range_result
        
        results["tracks"][track.name] = track_results
    
    return results


def evaluate_midi_file(
    midi_path: Path,
    report_path: Path,
    plan_path: Optional[Path] = None,
    config_path: Optional[Path] = None
):
    """Evaluate MIDI file and write report."""
    plan = None
    if plan_path and plan_path.exists():
        with open(plan_path, "r") as f:
            plan_data = json.load(f)
            # Reconstruct plan (simplified)
            from .plan import GlobalPlan, FormSection, ChordEvent
            plan = GlobalPlan(
                tempo=plan_data["tempo"],
                time_signature=plan_data["time_signature"],
                key=plan_data["key"],
                bars=plan_data["bars"],
                swing=plan_data["swing"],
                quantize=plan_data["quantize"],
                form=[FormSection(**s) for s in plan_data["form"]],
                chord_timeline=[ChordEvent(**e) for e in plan_data["chord_timeline"]]
            )
    
    config = None
    if config_path and config_path.exists():
        from .config import Config
        config_obj = Config.from_yaml(config_path)
        config = config_obj.to_dict()
    
    results = evaluate_midi(midi_path, plan=plan, config=config)
    
    with open(report_path, "w") as f:
        json.dump(results, f, indent=2)
    
    return results
