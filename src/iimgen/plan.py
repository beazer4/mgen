"""Global plan schema for music generation."""

from typing import List, Optional, Dict, Any
from dataclasses import dataclass, asdict
from fractions import Fraction


@dataclass
class ChordEvent:
    """A chord event at a specific time."""
    time: float  # in beats
    chord: str  # e.g., "C:maj", "Am:min"
    bar: int  # bar number (1-indexed)
    beat: float  # beat within bar (1.0 = downbeat)


@dataclass
class FormSection:
    """A form section."""
    name: str
    start_bar: int
    end_bar: int  # inclusive


@dataclass
class GlobalPlan:
    """Global plan for music generation."""
    tempo: int
    time_signature: str
    key: str  # e.g., "C:maj"
    bars: int
    swing: float
    quantize: str  # e.g., "1/16"
    form: List[FormSection]
    chord_timeline: List[ChordEvent]
    
    def get_beats_per_bar(self) -> float:
        """Get beats per bar from time signature."""
        num, denom = map(int, self.time_signature.split("/"))
        return float(num)
    
    def get_quantize_ticks(self) -> float:
        """Get quantize resolution in beats."""
        if "/" in self.quantize:
            num, denom = map(int, self.quantize.split("/"))
            return float(num) / float(denom)
        return 0.25  # default to 16th notes
    
    def get_chord_at(self, time: float) -> Optional[str]:
        """Get the chord at a given time (in beats)."""
        if not self.chord_timeline:
            return None
        # Find the most recent chord event <= time
        for event in reversed(self.chord_timeline):
            if event.time <= time:
                return event.chord
        return self.chord_timeline[0].chord if self.chord_timeline else None
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "tempo": self.tempo,
            "time_signature": self.time_signature,
            "key": self.key,
            "bars": self.bars,
            "swing": self.swing,
            "quantize": self.quantize,
            "form": [{"name": s.name, "start_bar": s.start_bar, "end_bar": s.end_bar} for s in self.form],
            "chord_timeline": [
                {
                    "time": e.time,
                    "chord": e.chord,
                    "bar": e.bar,
                    "beat": e.beat
                }
                for e in self.chord_timeline
            ]
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "GlobalPlan":
        """Load GlobalPlan from dictionary (e.g. from plan.json)."""
        form = [
            FormSection(name=s["name"], start_bar=s["start_bar"], end_bar=s["end_bar"])
            for s in d.get("form", [])
        ]
        chord_timeline = [
            ChordEvent(time=e["time"], chord=e["chord"], bar=e["bar"], beat=e["beat"])
            for e in d.get("chord_timeline", [])
        ]
        return cls(
            tempo=int(d["tempo"]),
            time_signature=d["time_signature"],
            key=d["key"],
            bars=int(d["bars"]),
            swing=float(d["swing"]),
            quantize=d["quantize"],
            form=form,
            chord_timeline=chord_timeline,
        )
