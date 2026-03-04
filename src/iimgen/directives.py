"""Parse text directives into structured style controls for generation."""

import re
from typing import Any, Dict, List


def _split_phrases(text: str) -> List[str]:
    """Split by comma or newline, strip, lower, drop empty."""
    parts = re.split(r"[,;\n]+", text)
    return [p.strip().lower() for p in parts if p.strip()]


# Mapping: phrase (or substring) -> list of (control_path, value)
# control_path is dot-separated e.g. "key_mode", "sections.chorus.density"
DIRECTIVE_MAP: Dict[str, List[tuple]] = {
    "darker": [("key_mode", "minor"), ("velocity_scale", 0.9)],
    "dark": [("key_mode", "minor")],
    "brighter": [("key_mode", "major"), ("velocity_scale", 1.05)],
    "bright": [("key_mode", "major")],
    "simpler": [("density_target", 0.6), ("melody_note_lengths", "longer")],
    "simple": [("density_target", 0.5)],
    "sparser": [("density_target", 0.4)],
    "sparse": [("density_target", 0.4)],
    "busier": [("density_target", 1.2)],
    "busy": [("density_target", 1.2)],
    "more energetic": [("velocity_scale", 1.1), ("density_target", 1.1)],
    "energetic": [("velocity_scale", 1.1)],
    "calmer": [("velocity_scale", 0.85), ("density_target", 0.7)],
    "calm": [("velocity_scale", 0.85)],
    "simpler chorus": [("sections.chorus.density", 0.5), ("sections.chorus.melody_note_lengths", "longer")],
    "simpler verse": [("sections.verse.density", 0.5)],
    "busier drums": [("instruments.drums.density", 1.3)],
    "sparser verse": [("sections.verse.density", 0.4)],
    "more energetic chorus": [("sections.chorus.velocity_scale", 1.15)],
}


def parse_directives(directive_text: str) -> Dict[str, Any]:
    """
    Parse a directives string (comma/newline separated phrases) into a structured
    StyleControls-like dict. Later keys override earlier; section keys are merged.
    """
    phrases = _split_phrases(directive_text)
    controls: Dict[str, Any] = {}
    for phrase in phrases:
        matched = False
        for key_phrase, adjustments in DIRECTIVE_MAP.items():
            if key_phrase in phrase:
                for path, value in adjustments:
                    if path.startswith("sections."):
                        # e.g. sections.chorus.density -> merge into controls["sections"]["chorus"]["density"]
                        parts = path.split(".")
                        if "sections" not in controls:
                            controls["sections"] = {}
                        sec = parts[1]  # chorus, verse, etc.
                        if sec not in controls["sections"]:
                            controls["sections"][sec] = {}
                        controls["sections"][sec][parts[2]] = value
                    else:
                        controls[path] = value
                    matched = True
        if not matched and phrase:
            # Unknown directive: store as freeform for reproducibility
            controls.setdefault("freeform", []).append(phrase)
    return controls


def apply_key_mode_from_controls(key: str, style_controls: Dict[str, Any]) -> str:
    """If style_controls has key_mode minor/major, adjust key string (e.g. C:maj -> C:min)."""
    mode = style_controls.get("key_mode")
    if not mode or ":" not in key:
        return key
    root = key.split(":")[0]
    return f"{root}:min" if mode == "minor" else f"{root}:maj"
