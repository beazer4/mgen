"""MIDI to WAV rendering via FluidSynth. Graceful fallback if FluidSynth unavailable."""

import subprocess
import tempfile
from pathlib import Path
from typing import Optional, Tuple

_FLUIDSYNTH_AVAILABLE: Optional[bool] = None
_FLUIDSYNTH_MESSAGE: Optional[str] = None


def check_fluidsynth(soundfont_path: Optional[Path] = None) -> Tuple[bool, str]:
    """
    Check if FluidSynth is usable. Returns (available, message).
    If soundfont_path is given and missing, returns (False, "SoundFont not found at ...").
    """
    global _FLUIDSYNTH_AVAILABLE, _FLUIDSYNTH_MESSAGE
    if _FLUIDSYNTH_AVAILABLE is not None and soundfont_path is None:
        return _FLUIDSYNTH_AVAILABLE, _FLUIDSYNTH_MESSAGE or ""

    if soundfont_path is not None and not soundfont_path.exists():
        return False, f"SoundFont not found at {soundfont_path}"

    # Prefer CLI so we don't require pyfluidsynth
    try:
        r = subprocess.run(
            ["fluidsynth", "-h"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if r.returncode == 0 or "Usage" in (r.stdout or "") or "usage" in (r.stderr or ""):
            if soundfont_path is None:
                _FLUIDSYNTH_AVAILABLE = True
                _FLUIDSYNTH_MESSAGE = "FluidSynth CLI found; set soundfont_path for audio."
                return True, _FLUIDSYNTH_MESSAGE
            _FLUIDSYNTH_AVAILABLE = True
            _FLUIDSYNTH_MESSAGE = "FluidSynth ready."
            return True, _FLUIDSYNTH_MESSAGE
    except FileNotFoundError:
        pass
    except Exception as e:
        _FLUIDSYNTH_MESSAGE = str(e)

    _FLUIDSYNTH_AVAILABLE = False
    _FLUIDSYNTH_MESSAGE = (
        "FluidSynth not installed or not on PATH. "
        "Install FluidSynth and a SoundFont (e.g. FluidR3_GM.sf2) for WAV playback."
    )
    return False, _FLUIDSYNTH_MESSAGE


def midi_to_wav_cli(midi_path: Path, wav_path: Path, soundfont_path: Path) -> bool:
    """Render MIDI to WAV using fluidsynth CLI. Returns True on success."""
    try:
        subprocess.run(
            [
                "fluidsynth",
                "-ni",
                str(soundfont_path),
                str(midi_path),
                "-F",
                str(wav_path),
                "-r",
                "44100",
            ],
            check=True,
            capture_output=True,
            timeout=120,
        )
        return wav_path.exists()
    except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
        return False


def midi_to_wav(
    midi_path: Path,
    wav_path: Path,
    soundfont_path: Optional[Path] = None,
) -> bool:
    """
    Render MIDI file to WAV. Uses FluidSynth CLI.
    Returns True if WAV was written; False if FluidSynth/soundfont unavailable or error.
    """
    if soundfont_path is None or not soundfont_path.exists():
        return False
    return midi_to_wav_cli(midi_path, wav_path, soundfont_path)
