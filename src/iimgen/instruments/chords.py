"""Chord generation module."""

from typing import List
import random
from ..plan import GlobalPlan, ChordEvent
from ..config import Config
from ..models.musiclang_chords import MusicLangChordGenerator


LETTER_SCALE = ["C", "D", "E", "F", "G", "A", "B"]


def _scale_for_key(key: str) -> List[str]:
    """Return simple letter-only scale degrees for a key like 'C:maj' or 'G:min'."""
    root, _mode = key.split(":")
    root_note = root[0].upper()
    if root_note not in LETTER_SCALE:
        root_note = "C"
    idx = LETTER_SCALE.index(root_note)
    return LETTER_SCALE[idx:] + LETTER_SCALE[:idx]


def _roman_to_chord(roman: str, key: str) -> str:
    """Map a Roman numeral like 'I', 'vi' to a chord string like 'C:maj'."""
    roman = roman.strip()
    if not roman:
        return key

    # Degree: I..VII mapped to 1..7
    roman_map = {
        "I": 1,
        "II": 2,
        "III": 3,
        "IV": 4,
        "V": 5,
        "VI": 6,
        "VII": 7,
        "i": 1,
        "ii": 2,
        "iii": 3,
        "iv": 4,
        "v": 5,
        "vi": 6,
        "vii": 7,
    }
    base = roman.rstrip("°o")  # strip dim symbols if present
    degree = roman_map.get(base, 1)

    scale = _scale_for_key(key)
    root_letter = scale[(degree - 1) % len(scale)]

    # Quality: uppercase -> major, lowercase -> minor, dim symbols -> dim
    if "°" in roman or "o" in roman:
        quality = "dim"
    elif roman[0].isupper():
        quality = "maj"
    else:
        quality = "min"

    return f"{root_letter}:{quality}"


def generate_chords(
    config: Config,
    plan: GlobalPlan,
    device: str = "auto",
    require_model: bool = False,
) -> List[ChordEvent]:
    """Generate chord timeline from config."""
    chord_events = []
    beats_per_bar = plan.get_beats_per_bar()

    if config.chords.mode == "manual" and config.chords.progression:
        # Use manual progression (explicit chord names).
        progression = config.chords.progression
        for bar in range(1, plan.bars + 1):
            # Simple rule: one chord per bar, cycle through progression.
            chord_idx = (bar - 1) % len(progression)
            chord = progression[chord_idx]
            event = ChordEvent(
                time=(bar - 1) * beats_per_bar,
                chord=chord,
                bar=bar,
                beat=1.0,
            )
            chord_events.append(event)

    elif config.chords.mode == "roman_list" and config.chords.roman_progressions:
        # Choose one Roman-numeral progression relative to the key, then map to chords.
        roman_prog = random.choice(config.chords.roman_progressions)
        chord_names = [_roman_to_chord(rn, plan.key) for rn in roman_prog]

        # Display which progression was chosen, both as Roman numerals and as
        # concrete chords in the current key, so the user can see what was used.
        try:
            roman_str = " ".join(roman_prog)
            chord_str = " ".join(chord_names)
            print(f"Chord progression (roman): {roman_str}")
            print(f"Chord progression (in {plan.key}): {chord_str}")
        except Exception:
            # Avoid breaking generation just because of a logging issue.
            pass
        for bar in range(1, plan.bars + 1):
            # One chord per bar, repeating the chosen progression.
            chord_idx = (bar - 1) % len(chord_names)
            chord = chord_names[chord_idx]
            event = ChordEvent(
                time=(bar - 1) * beats_per_bar,
                chord=chord,
                bar=bar,
                beat=1.0,
            )
            chord_events.append(event)

    else:
        # Use MusicLang model.
        generator = MusicLangChordGenerator(device=device if device != "auto" else None)
        template = config.chords.prompt or "key: {key}, generate {bars} bars of chords"
        prompt = template.format(key=plan.key, bars=plan.bars)
        chords = generator.generate(prompt, num_chords=plan.bars)

        # If the underlying HF model failed to load, MusicLangChordGenerator
        # will have switched to fallback mode. In strict mode we treat this as
        # a hard error so the caller can abort the whole generation instead of
        # silently using a fixed progression.
        if require_model and generator.use_fallback:
            raise RuntimeError(
                "MusicLang chord model failed to load; aborting because strict "
                "model usage is required."
            )

        # Add a bit of stochastic variation even if the model tends to return
        # a similar progression: randomly rotate the starting point so the same
        # chord list yields different bar mappings across runs.
        start_offset = 0
        if chords:
            start_offset = random.randint(0, len(chords) - 1)

        for bar in range(1, plan.bars + 1):
            if chords:
                chord_idx = (start_offset + bar - 1) % len(chords)
                chord = chords[chord_idx]
            else:
                chord = f"{plan.key.split(':')[0]}:maj"
            event = ChordEvent(
                time=(bar - 1) * beats_per_bar,
                chord=chord,
                bar=bar,
                beat=1.0,
            )
            chord_events.append(event)

    return chord_events
