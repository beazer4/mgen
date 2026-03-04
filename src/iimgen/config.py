"""Configuration loading and validation using Pydantic."""

import yaml
from pathlib import Path
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field, field_validator


class FormSection(BaseModel):
    """A form section (e.g., verse, chorus)."""
    name: str
    bars: int


class GlobalConfig(BaseModel):
    """Global music parameters."""
    tempo: int = Field(default=120, ge=40, le=200)
    time_signature: str = Field(default="4/4")
    key: str = Field(default="C:maj")
    bars: int = Field(default=16, ge=1)
    swing: float = Field(default=0.0, ge=0.0, le=1.0)
    quantize: str = Field(default="1/16")
    form: List[FormSection] = Field(default_factory=lambda: [FormSection(name="A", bars=16)])


class ChordsConfig(BaseModel):
    """Chord generation configuration."""
    mode: str = Field(default="musiclang")  # "musiclang", "manual", or "roman_list"
    progression: Optional[List[str]] = None  # Used if mode="manual"
    roman_progressions: Optional[List[List[str]]] = None  # Used if mode="roman_list"
    # Prompt for chord model (when mode is not "manual"). Use {key} and {bars} as placeholders.
    prompt: Optional[str] = None  # default: "key: {key}, generate {bars} bars of chords"


class InstrumentConfig(BaseModel):
    """Per-instrument configuration."""
    enabled: bool = True
    temperature: float = Field(default=1.0, ge=0.1, le=2.0)
    range: Optional[List[str]] = None  # ["C4", "A5"] format
    voicing: Optional[str] = None  # For harmony: "block", "spread", etc.


class InstrumentsConfig(BaseModel):
    """All instrument configurations."""
    drums: InstrumentConfig = Field(default_factory=lambda: InstrumentConfig())
    bass: InstrumentConfig = Field(default_factory=lambda: InstrumentConfig())
    harmony: InstrumentConfig = Field(default_factory=lambda: InstrumentConfig())
    melody: InstrumentConfig = Field(default_factory=lambda: InstrumentConfig())


class Config(BaseModel):
    """Root configuration model."""
    global_: GlobalConfig = Field(alias="global")
    chords: ChordsConfig = Field(default_factory=lambda: ChordsConfig())
    instruments: InstrumentsConfig = Field(default_factory=lambda: InstrumentsConfig())
    sections: Optional[Dict[str, Any]] = None  # e.g. sections.A.density, sections.B.melody_note_lengths
    conditioning: Optional[Dict[str, Any]] = None  # use_context_midi: bool, context_instruments: [harmony, bass, drums]

    class Config:
        populate_by_name = True

    @classmethod
    def from_yaml(cls, path: Path) -> "Config":
        """Load configuration from YAML file."""
        with open(path, "r") as f:
            data = yaml.safe_load(f)
        return cls(**data)

    @classmethod
    def from_yaml_string(cls, yaml_str: str) -> "Config":
        """Load configuration from YAML string (e.g. config editor)."""
        data = yaml.safe_load(yaml_str)
        if not data:
            raise ValueError("Empty YAML")
        return cls(**data)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Config":
        """Load configuration from dictionary."""
        return cls.model_validate(data)

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return self.model_dump(by_alias=True, exclude_none=True)
