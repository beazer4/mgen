# Instrument-Independent AI Music Generator (IIMGen)

A modular, pretrained-only pipeline for generating multi-track MIDI files using Hugging Face models and deterministic post-processing.

## Features

- **Multi-track generation**: Separate tracks for chords/harmony, drums, bass, and melody
- **Pretrained models**: Uses Hugging Face models (MusicLang for chords, Orpheus for symbolic generation)
- **Fallback modes**: Works even when models fail to load, using deterministic pattern generators
- **Post-processing**: Quantization, swing, humanization, pitch range constraints, chord-tone snapping
- **CLI interface**: Simple command-line interface for generation and evaluation
- **YAML configuration**: Easy-to-use configuration files

## Installation

```bash
# Clone the repository
git clone <repo-url>
cd mgen

# Install dependencies
pip install -e .
```

## Quick Start

### Interactive app (recommended)

Run the Streamlit app for full UI: config editor, one-click generate, playback, stem regeneration, bar-level editing, and A/B compare.

```bash
pip install -e .
streamlit run app.py
```

Then:
1. Edit config YAML (or use defaults) and click **Validate**
2. Optionally set **Directives** (e.g. "darker", "simpler chorus") and **Section overrides**
3. Click **Generate New Song** → MIDI and stems are saved under `runs/<run_id>/`
4. Set **SoundFont path** in the sidebar (e.g. path to `FluidR3_GM.sf2`) for WAV playback
5. In **Regenerate**, choose a run and which stems to regenerate (e.g. melody only)
6. In **Bar edit**, regenerate only bars 9–16 for one instrument and splice into the stem
7. In **Playback**, use **Use A** / **Use B** to switch between two runs for quick A/B compare

**FluidSynth (optional, for WAV playback):**
- Install FluidSynth: macOS `brew install fluid-synth`; Linux `apt install fluidsynth`; Windows download from [fluidproject.org](https://fluidproject.org).
- Download a free SoundFont (e.g. FluidR3_GM.sf2) and set its path in the app sidebar. Do not commit or hardcode external SoundFont URLs.
- If FluidSynth is not installed, the app still works: you get MIDI and can download it; the app shows a clear message.

### Generate a song (CLI)

```bash
python -m iimgen generate --config configs/example_pop_8bars.yaml --out out/song.mid
```

This will:
1. Load the configuration
2. Generate chord progression
3. Generate tracks for each enabled instrument
4. Apply post-processing (quantization, swing, etc.)
5. Merge tracks into a multi-track MIDI file
6. Save the MIDI file and a plan JSON file

To save stems and a run for the app:

```bash
python -m iimgen generate --config configs/example_pop_8bars.yaml --out runs/my_run/song.mid --plan-out runs/my_run/plan.json
# Then create runs/my_run/stems/ and runs/my_run/lock.json manually, or use the app to generate (it does this automatically).
```

### Regenerate only selected stems (CLI)

```bash
python -m iimgen regenerate --base-run <run_id> --only melody drums --out-run <new_run_id>
```

### Evaluate a generated MIDI

```bash
python -m iimgen eval --midi out/song.mid --report out/report.json --plan out/song.json
```

## Configuration

Configuration files are YAML format. See `configs/example_minimal.yaml` and `configs/example_pop_8bars.yaml` for examples.

### Global Settings

- `tempo`: BPM (40-200)
- `time_signature`: e.g., "4/4"
- `key`: e.g., "C:maj" or "Am:min"
- `bars`: Total number of bars
- `swing`: Swing amount (0.0-1.0)
- `quantize`: Quantization grid, e.g., "1/16" for 16th notes
- `form`: List of form sections with names and bar counts

### Chords

- `mode`: "musiclang" (use model) or "manual" (use provided progression)
- `progression`: List of chords (required if mode="manual")
- `prompt`: Optional text prompt for the chord model when `mode` is not `"manual"`. Use `{key}` and `{bars}` as placeholders. Default: `"key: {key}, generate {bars} bars of chords"`. Example: `"key: {key}, {bars} bars, jazz progression"`.

### Instruments

Each instrument can be configured with:
- `enabled`: true/false
- `temperature`: Generation temperature (0.1-2.0)
- `range`: Pitch range as ["C4", "A5"]
- `voicing`: For harmony, "block" or "spread"

## Prompts (what goes to the models)

- **Chord model (MusicLang)**  
  When chords are not manual, the only model that currently receives a text prompt is the chord model. The prompt is built in `src/iimgen/instruments/chords.py` and sent to `MusicLangChordGenerator`.  
  **Default prompt:** `"key: {key}, generate {bars} bars of chords"`.  
  **How to change it:** set `chords.prompt` in your YAML (see Configuration → Chords above). Use `{key}` and `{bars}` in the string; they are replaced with the plan key and bar count.

- **Melody (Orpheus)**  
  The Orpheus model has a `generate(prompt, ...)` API but the melody path does not pass a text prompt yet; it uses the deterministic fallback. Adding a configurable melody prompt would require wiring a prompt from config into `src/iimgen/instruments/melody.py` and calling the Orpheus generator with it.

- **Drums / bass / harmony**  
  These are deterministic from the plan (chord timeline, tempo, etc.); no text prompt is sent to a model.

## How It Works

### Global Plan

The pipeline starts by building a `GlobalPlan` from the configuration:
- Tempo, time signature, key, form sections
- Chord timeline: chord events at specific times
- This plan guides all instrument generation

### Instrument Modules

Each instrument module (`chords.py`, `drums.py`, `bass.py`, `melody.py`, `harmony.py`):
1. Receives the global plan
2. Optionally uses a Hugging Face model (with fallback)
3. Generates MIDI notes for its track
4. Returns a `MIDITrack` object

### Post-Processing

All tracks go through post-processing:
- **Quantization**: Snap notes to grid
- **Swing**: Apply swing to off-beat notes
- **Humanization**: Small random timing offsets (optional)
- **Pitch range**: Clamp pitches to configured ranges
- **Chord-tone snapping**: Snap strong beats to chord tones (bass/melody)
- **Density control**: Limit notes per beat

### Model Adapters

Models are wrapped in adapters (`models/hf_base.py`, `models/musiclang_chords.py`, `models/orpheus.py`):
- Base `Generator` interface
- Automatic fallback if model fails to load
- Device detection (CPU/CUDA/MPS)

## Adding a New Instrument Module

1. Create a new file in `src/iimgen/instruments/`, e.g., `strings.py`
2. Implement a `generate_*` function that:
   - Takes `plan: GlobalPlan`, `config: Config`, and optional parameters
   - Returns a `MIDITrack`
3. Add the instrument to `pipeline.py`:
   ```python
   if config.instruments.strings.enabled:
       strings_track = strings.generate_strings(plan, config, device=device)
       strings_track = postprocess_track(strings_track, plan, config, "strings")
       tracks.append(strings_track)
   ```
4. Add configuration in `config.py`:
   ```python
   strings: InstrumentConfig = Field(default_factory=lambda: InstrumentConfig())
   ```

## Example configs

- `configs/example_minimal.yaml` – minimal 8-bar
- `configs/example_pop_8bars.yaml` – 16-bar verse/chorus with manual chords
- `configs/example_directives_darker.yaml` – darker key/minor feel
- `configs/example_sections.yaml` – section overrides (Verse/Chorus density)

In the app, use **Directives** (e.g. "darker", "simpler chorus", "more energetic") to map to key mode, density, and section-level controls; these are stored in `lock.json` for reproducibility.

## CLI Options

### Generate

- `--config`: Path to YAML config (required)
- `--out`: Output MIDI path (default: `out/song.mid`)
- `--plan-out`: Output plan JSON path (default: same as `--out` with `.json`)
- `--seed`: Random seed for reproducibility
- `--device`: Device to use (`auto`, `cpu`, `cuda`, `mps`)
- `--humanize`: Add humanization to timing

### Regenerate

- `--base-run`: Run ID to use as base (plan + existing stems)
- `--only`: Instruments to regenerate (default: `melody`), e.g. `--only melody drums`
- `--out-run`: New run ID (default: new timestamped id)
- `--runs-dir`: Runs directory (default: `runs/`)
- `--seed`: Override seed for regenerated stems
- `--no-keep-seeds`: Use `--seed` for all regenerated stems
- `--device`, `--humanize`: Same as generate

### Eval

- `--midi`: MIDI file to evaluate (required)
- `--report`: Output report JSON path (default: `out/report.json`)
- `--plan`: Plan JSON file (optional, for chord-tone checking)
- `--config`: Config YAML file (optional, for range checking)

## Evaluation

The evaluation script checks:
- **Pitch range violations**: Notes outside configured ranges
- **Quantization**: Notes off the grid
- **Note density**: Notes per beat
- **Chord-tone adherence**: Strong beats matching chord tones

## Model Integration Status

- ✅ **MusicLang Chords**: Wrapped with fallback
- ✅ **Orpheus**: Wrapped with fallback (TODO: implement actual generation)
- ⚠️ **Fallback modes**: All instruments have deterministic fallbacks

When models fail to load, the pipeline automatically uses fallback generators that produce simple but valid patterns.

## Output Format

**CLI (single run):** `--out` and `--plan-out` point to your chosen paths.

**App / run layout:** Each generate or regenerate creates `runs/<run_id>/`:
- `song.mid` – combined MIDI
- `song.wav` – rendered WAV (if FluidSynth + SoundFont configured)
- `plan.json` – global plan (tempo, key, form, chord_timeline)
- `lock.json` – per-stem seeds, config snapshot, directives, style_controls
- `stems/` – `drums.mid`, `bass.mid`, `harmony.mid`, `melody.mid`

Generated MIDI is multi-track: Harmony, Drums, Bass, Melody. Each track can be edited separately in a DAW.

## Requirements

- Python 3.11+
- torch, transformers, mido, pretty_midi, pydantic, pyyaml, tqdm, numpy
- **streamlit** (for the interactive app)
- **FluidSynth** (optional): for MIDI → WAV in the app; install separately and set SoundFont path in the app

## License

[Add your license here]

## Contributing

[Add contribution guidelines here]
