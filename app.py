"""
Streamlit UI for Instrument-Independent AI Music Generator.
Run: streamlit run app.py
"""

import base64
import io
import zipfile
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

# Add src to path so we can import iimgen when run from repo root
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from iimgen.config import Config
from iimgen.pipeline import generate_song, regenerate_song
from iimgen.app_state import (
    RUNS_DIR,
    create_run_id,
    list_runs,
    run_exists,
    get_run_path,
    load_plan,
    load_stems,
    load_lock,
    save_run,
)
from iimgen.render import check_fluidsynth, midi_to_wav
from iimgen.directives import parse_directives, apply_key_mode_from_controls

# Default config YAML for editor
DEFAULT_CONFIG_YAML = """global:
  tempo: 120
  time_signature: "4/4"
  key: "C:maj"
  bars: 16
  swing: 0.0
  quantize: "1/16"
  form:
    - {name: "A", bars: 8}
    - {name: "B", bars: 8}

chords:
  mode: "manual"
  progression: ["C:maj", "Am:min", "F:maj", "G:maj"]

instruments:
  drums:
    enabled: true
    temperature: 1.0
  bass:
    enabled: true
    temperature: 1.0
    range: ["E1", "C3"]
  harmony:
    enabled: true
    voicing: "block"
  melody:
    enabled: true
    temperature: 1.0
    range: ["C4", "A5"]
"""

MIDI_PLAYER_BUNDLE = "https://cdn.jsdelivr.net/combine/npm/tone@14.7.58,npm/@magenta/music@1.23.1/es6/core.js,npm/html-midi-player@1.5.0"


def _parse_chords_list(chords_text: str):
    raw = [c.strip() for c in (chords_text or "").replace("\n", ",").split(",")]
    return [c for c in raw if c]


def render_midi_player(midi_bytes: bytes, element_id: str, *, height: int = 260):
    b64 = base64.b64encode(midi_bytes).decode("ascii")
    src = f"data:audio/midi;base64,{b64}"
    html = f"""
<div>
  <script src="{MIDI_PLAYER_BUNDLE}"></script>
  <midi-player
    id="{element_id}"
    src="{src}"
    sound-font
    visualizer="#{element_id}_vis"
    style="width: 100%;"
  ></midi-player>
  <midi-visualizer
    id="{element_id}_vis"
    type="piano-roll"
    style="width: 100%; height: 160px;"
  ></midi-visualizer>
</div>
"""
    components.html(html, height=height)


def ensure_config_in_state():
    if "config_yaml" not in st.session_state:
        st.session_state.config_yaml = DEFAULT_CONFIG_YAML
    if "config_valid" not in st.session_state:
        st.session_state.config_valid = None
    if "config_error" not in st.session_state:
        st.session_state.config_error = None
    if "current_run_id" not in st.session_state:
        st.session_state.current_run_id = None
    if "ab_run_a" not in st.session_state:
        st.session_state.ab_run_a = None
    if "ab_run_b" not in st.session_state:
        st.session_state.ab_run_b = None


def validate_config(yaml_str: str):
    """Return (Config, None) or (None, error_message)."""
    try:
        config = Config.from_yaml_string(yaml_str)
        return config, None
    except Exception as e:
        return None, str(e)


def main():
    st.set_page_config(page_title="IIMGen", layout="wide")
    ensure_config_in_state()

    # Sidebar: runs list, soundfont, A/B
    with st.sidebar:
        st.title("Runs")
        runs = list_runs()
        if runs:
            selected = st.selectbox(
                "Select run",
                options=[""] + runs,
                format_func=lambda x: x or "(none)",
                key="sidebar_run_select",
            )
            if selected:
                st.session_state.current_run_id = selected
                run_path = get_run_path(selected)
                st.caption(f"`{run_path}`")
            elif not st.session_state.current_run_id and runs:
                st.session_state.current_run_id = runs[0]
        else:
            st.caption("No runs yet. Generate a song first.")

        st.divider()
        st.subheader("Audio")
        soundfont_path = st.text_input(
            "SoundFont path (optional)",
            value=st.session_state.get("soundfont_path", ""),
            key="soundfont_path",
            help="Path to .sf2 file (e.g. FluidR3_GM.sf2) for WAV playback.",
        )
        if soundfont_path:
            p = Path(soundfont_path).expanduser()
            ok, msg = check_fluidsynth(p)
            if ok:
                st.success("FluidSynth ready")
            else:
                st.warning(msg)
        else:
            ok, msg = check_fluidsynth(None)
            if not ok:
                st.info(msg)

        st.divider()
        st.subheader("A/B Compare")
        ab_runs = [""] + list_runs()
        st.session_state.ab_run_a = st.selectbox("A", ab_runs, key="ab_a")
        st.session_state.ab_run_b = st.selectbox("B", ab_runs, key="ab_b")

    # Main: tabs
    tab_mvp, tab_config, tab_generate, tab_regenerate, tab_bars, tab_playback = st.tabs([
        "MVP (simple)",
        "Config",
        "Generate",
        "Regenerate",
        "Bar edit",
        "Playback",
    ])

    with tab_mvp:
        st.subheader("MVP: tempo + key + chords → stems → regenerate → download")
        col_a, col_b, col_c = st.columns(3)
        with col_a:
            tempo = st.number_input("Tempo (BPM)", min_value=40, max_value=200, value=120, step=1, key="mvp_tempo")
            time_sig = st.text_input("Time signature", value="4/4", key="mvp_time_sig")
        with col_b:
            key = st.text_input("Key", value="C:maj", key="mvp_key", help='Format like "C:maj" or "A:min"')
            bars = st.number_input("Bars", min_value=1, max_value=256, value=16, step=1, key="mvp_bars")
        with col_c:
            harmony_voicing = st.selectbox("Chord voicing", ["block", "spread"], index=0, key="mvp_voicing")

        st.divider()
        chords_mode = st.radio("Chords", ["Manual (I enter chords)", "Auto-generate"], index=0, horizontal=True, key="mvp_chords_mode")
        chords_text = ""
        chord_prompt = None
        if chords_mode.startswith("Manual"):
            chords_text = st.text_area(
                "Chord progression (comma or newline separated)",
                value="C:maj, Am:min, F:maj, G:maj",
                height=80,
                key="mvp_chords_text",
            )
        else:
            chord_prompt = st.text_input(
                "Chord prompt (sent to chord model)",
                value="key: {key}, generate {bars} bars of chords",
                key="mvp_chord_prompt",
            )

        st.divider()
        col_seed, col_btn, _ = st.columns([1, 1, 2])
        with col_seed:
            use_seed = st.checkbox("Use seed", value=False, key="mvp_use_seed")
            seed_val = st.number_input("Seed", min_value=0, value=0, step=1, key="mvp_seed_val", disabled=not use_seed)
        with col_btn:
            if st.button("Generate (MVP)", type="primary", key="mvp_generate_btn"):
                progression = _parse_chords_list(chords_text)
                if chords_mode.startswith("Manual") and not progression:
                    st.error("Please enter at least 1 chord for manual mode.")
                    st.stop()

                config_dict = {
                    "global": {
                        "tempo": int(tempo),
                        "time_signature": str(time_sig),
                        "key": str(key),
                        "bars": int(bars),
                        "swing": 0.0,
                        "quantize": "1/16",
                        "form": [{"name": "A", "bars": int(bars)}],
                    },
                    "chords": {
                        "mode": "manual" if chords_mode.startswith("Manual") else "musiclang",
                        "progression": progression if chords_mode.startswith("Manual") else None,
                        "prompt": chord_prompt if not chords_mode.startswith("Manual") else None,
                    },
                    "instruments": {
                        "drums": {"enabled": True, "temperature": 1.0},
                        "bass": {"enabled": True, "temperature": 1.0, "range": ["E1", "C3"]},
                        "harmony": {"enabled": True, "voicing": harmony_voicing},
                        "melody": {"enabled": True, "temperature": 1.0, "range": ["C4", "A5"]},
                    },
                }
                config = Config.from_dict(config_dict)

                run_id = create_run_id()
                run_path = get_run_path(run_id)
                run_path.mkdir(parents=True, exist_ok=True)
                midi_path = run_path / "song.mid"
                plan_path = run_path / "plan.json"
                stems_dir = run_path / "stems"
                lock_path = run_path / "lock.json"

                with st.spinner("Generating..."):
                    try:
                        generate_song(
                            config=config,
                            output_path=midi_path,
                            plan_output_path=plan_path,
                            device="auto",
                            seed=int(seed_val) if use_seed else None,
                            humanize=False,
                            stems_dir=stems_dir,
                            lock_output_path=lock_path,
                            config_snapshot=config_dict,
                        )
                    except Exception as e:
                        st.exception(e)
                        st.stop()

                st.session_state.current_run_id = run_id
                st.success(f"Generated run **{run_id}**")
                st.rerun()

        st.divider()
        st.subheader("Listen & iterate (current run)")
        run_id = st.session_state.current_run_id or (runs[0] if runs else None)
        if not run_id or not run_exists(run_id):
            st.info("Generate a run above, or select an existing run in the sidebar.")
        else:
            run_path = get_run_path(run_id)
            stems_dir = run_path / "stems"
            if (run_path / "song.mid").exists():
                with open(run_path / "song.mid", "rb") as f:
                    render_midi_player(f.read(), f"mvp_{run_id}_song")

            if stems_dir.exists():
                st.caption("Stems")
                for stem_name in ["harmony", "drums", "bass", "melody"]:
                    p = stems_dir / f"{stem_name}.mid"
                    if not p.exists():
                        continue
                    st.markdown(f"**{stem_name}**")
                    with open(p, "rb") as f:
                        render_midi_player(f.read(), f"mvp_{run_id}_{stem_name}", height=230)

                st.divider()
                st.subheader("Regenerate one stem")
                regen_stem = st.selectbox("Stem", ["melody", "drums", "bass", "harmony"], key="mvp_regen_stem")
                regen_use_seed = st.checkbox("Use seed (regen)", value=False, key="mvp_regen_use_seed")
                regen_seed_val = st.number_input("Seed (regen)", min_value=0, value=0, step=1, key="mvp_regen_seed_val", disabled=not regen_use_seed)
                if st.button("Regenerate stem → new run", key="mvp_regen_btn"):
                    out_run = create_run_id()
                    per_stem = {regen_stem: int(regen_seed_val)} if regen_use_seed else None
                    try:
                        regenerate_song(
                            base_run_id=run_id,
                            only_instruments=[regen_stem],
                            output_run_id=out_run,
                            run_root=RUNS_DIR,
                            config=None,
                            device="auto",
                            per_stem_seeds=per_stem,
                            keep_seeds=False,
                            humanize=False,
                        )
                        st.session_state.current_run_id = out_run
                        st.success(f"Regenerated **{regen_stem}** → **{out_run}**")
                        st.rerun()
                    except Exception as e:
                        st.exception(e)

    with tab_config:
        st.subheader("Config editor")
        yaml_str = st.text_area(
            "YAML config",
            value=st.session_state.config_yaml,
            height=320,
            key="config_editor",
        )
        st.session_state.config_yaml = yaml_str
        col1, col2, _ = st.columns([1, 1, 3])
        with col1:
            if st.button("Validate"):
                config, err = validate_config(yaml_str)
                if err:
                    st.session_state.config_valid = False
                    st.session_state.config_error = err
                else:
                    st.session_state.config_valid = True
                    st.session_state.config_error = None
        with col2:
            # Friendly overrides (optional)
            st.caption("Quick overrides (edit YAML for full control)")
        if st.session_state.config_error:
            st.error(st.session_state.config_error)
        elif st.session_state.config_valid:
            st.success("Config valid")
        # Quick controls that sync back to YAML would require parsing and re-serializing; skip for now.

    with tab_generate:
        st.subheader("Generate New Song")
        directives_text = st.text_input(
            "Directives (optional)",
            placeholder="e.g. darker, simpler chorus, more energetic",
            key="directives_gen",
        )
        seed = st.number_input("Seed (optional)", value=None, min_value=0, format="%d", key="seed_gen")
        humanize = st.checkbox("Humanize", value=False, key="humanize_gen")
        config_pre, _ = validate_config(st.session_state.config_yaml)
        if config_pre and config_pre.global_.form:
            with st.expander("Section overrides"):
                for i, sec in enumerate(config_pre.global_.form):
                    st.slider(f"{sec.name} density", 0.0, 1.5, 1.0, key=f"sec_{i}_{sec.name}_density")
        if st.button("Generate New Song"):
            config, err = validate_config(st.session_state.config_yaml)
            if err:
                st.error(f"Invalid config: {err}")
            else:
                run_id = create_run_id()
                run_path = get_run_path(run_id)
                run_path.mkdir(parents=True, exist_ok=True)
                midi_path = run_path / "song.mid"
                plan_path = run_path / "plan.json"
                stems_dir = run_path / "stems"
                lock_path = run_path / "lock.json"

                # Apply directives to key if present
                style_controls = parse_directives(directives_text)
                config_dict = config.to_dict()
                if style_controls.get("key_mode"):
                    g = config_dict.get("global", {})
                    g["key"] = apply_key_mode_from_controls(g.get("key", "C:maj"), style_controls)
                    config_dict["global"] = g
                    config = Config.from_dict(config_dict)
                config_dict = config.to_dict()
                if config.global_.form:
                    section_overrides = {}
                    for i, sec in enumerate(config.global_.form):
                        k = f"sec_{i}_{sec.name}_density"
                        if k in st.session_state:
                            section_overrides[sec.name] = {"density": st.session_state[k]}
                    if section_overrides:
                        config_dict["sections"] = section_overrides
                        config = Config.from_dict(config_dict)
                        config_dict = config.to_dict()

                with st.spinner("Generating..."):
                    try:
                        plan = generate_song(
                            config=config,
                            output_path=midi_path,
                            plan_output_path=plan_path,
                            device="auto",
                            seed=seed,
                            humanize=humanize,
                            stems_dir=stems_dir,
                            lock_output_path=lock_path,
                            config_snapshot=config_dict,
                        )
                    except Exception as e:
                        st.exception(e)
                        st.stop()

                # Update lock with directives
                import json
                lock = load_lock(run_id)
                lock["directives"] = [p.strip() for p in directives_text.replace("\n", ",").split(",") if p.strip()] if directives_text else []
                lock["style_controls"] = style_controls
                with open(lock_path, "w") as f:
                    json.dump(lock, f, indent=2)

                # Render WAV if soundfont
                wav_path = run_path / "song.wav"
                sf_path = Path(soundfont_path).expanduser() if soundfont_path else None
                if sf_path and sf_path.exists():
                    if midi_to_wav(midi_path, wav_path, sf_path):
                        st.success(f"Rendered WAV: {wav_path}")
                    else:
                        st.warning("WAV render failed")
                else:
                    st.info("Set SoundFont path in sidebar for WAV playback.")

                st.session_state.current_run_id = run_id
                st.success(f"Generated run **{run_id}**")
                st.rerun()

    with tab_regenerate:
        st.subheader("Regenerate selected stems")
        if not runs:
            st.info("Generate a song first, then select a run in the sidebar.")
        else:
            base_run = st.selectbox("Base run", runs, key="regen_base")
            only = st.multiselect(
                "Instruments to regenerate",
                ["melody", "drums", "bass", "harmony"],
                default=["melody"],
                key="regen_only",
            )
            keep_seeds = st.checkbox("Keep existing seeds", value=True, key="regen_keep_seeds")
            new_seed = st.number_input("New seed (if not keeping)", value=None, min_value=0, format="%d", key="regen_seed")
            directives_regen = st.text_input("Directives (optional)", key="directives_regen")
            if st.button("Regenerate"):
                if not base_run or not only:
                    st.warning("Select base run and at least one instrument.")
                else:
                    out_run = create_run_id()
                    per_stem = {name: new_seed for name in only} if new_seed is not None else None
                    try:
                        regenerate_song(
                            base_run_id=base_run,
                            only_instruments=only,
                            output_run_id=out_run,
                            run_root=RUNS_DIR,
                            config=None,
                            device="auto",
                            per_stem_seeds=per_stem,
                            keep_seeds=keep_seeds,
                            humanize=False,
                        )
                        st.session_state.current_run_id = out_run
                        st.success(f"Regenerated to **{out_run}**")
                        st.rerun()
                    except Exception as e:
                        st.error(str(e))
                        st.exception(e)

    with tab_bars:
        st.subheader("Bar-range regeneration (inpainting)")
        if not runs:
            st.info("Generate a song first.")
        else:
            bar_run = st.selectbox("Run", runs, key="bar_run")
            bar_instrument = st.selectbox("Instrument", ["melody", "bass", "drums", "harmony"], key="bar_instrument")
            bar_start = st.number_input("Start bar (1-based)", min_value=1, value=9, key="bar_start")
            bar_end = st.number_input("End bar (inclusive)", min_value=1, value=16, key="bar_end")
            if bar_run and bar_start <= bar_end and st.button("Regenerate bars"):
                # Load plan and stems; regenerate only the selected instrument for the bar range;
                # then splice into stem and save new run.
                from iimgen.midi_utils import splice_region
                from iimgen.instruments import melody, bass, drums, harmony
                from iimgen.postprocess import postprocess_track

                plan = load_plan(bar_run)
                stems, _ = load_stems(bar_run)
                lock = load_lock(bar_run)
                config = Config.from_dict(lock["config_snapshot"]) if lock.get("config_snapshot") else None
                if not config:
                    st.error("Base run has no config snapshot.")
                else:
                    inst = bar_instrument.lower()
                    if inst not in stems:
                        st.error(f"No stem '{inst}' in run.")
                    else:
                        track = stems[inst]
                        beats_per_bar = plan.get_beats_per_bar()
                        quantize = plan.get_quantize_ticks()
                        # Generate full track for selected instrument, then take only bars [bar_start, bar_end]
                        if inst == "melody":
                            new_track = melody.generate_melody(plan, config, device="auto", seed=lock.get("seeds", {}).get("melody"))
                        elif inst == "bass":
                            new_track = bass.generate_bass(plan, config, device="auto")
                        elif inst == "drums":
                            new_track = drums.generate_drums(plan, config, device="auto")
                        else:
                            new_track = harmony.generate_harmony(plan, voicing=config.instruments.harmony.voicing or "block")
                        new_track = postprocess_track(
                            new_track, plan, config, inst, humanize=False,
                            snap_chord_tones=(inst in ("melody", "bass")),
                            snap_beats=[] if inst == "harmony" else [1.0, 3.0],
                        )
                        # Extract notes in bar range (relative to region start)
                        region_start_beat = (bar_start - 1) * beats_per_bar
                        region_end_beat = bar_end * beats_per_bar
                        new_notes_region = []
                        for start, end, pitch, vel in new_track.notes:
                            if region_start_beat <= start < region_end_beat:
                                new_notes_region.append((start - region_start_beat, end - region_start_beat, pitch, vel))
                        spliced = splice_region(track, bar_start, bar_end, beats_per_bar, new_notes_region, quantize)
                        out_run = create_run_id()
                        out_path = get_run_path(out_run)
                        out_path.mkdir(parents=True, exist_ok=True)
                        (out_path / "stems").mkdir(exist_ok=True)
                        stems_new = dict(stems)
                        stems_new[inst] = spliced
                        order = ["harmony", "drums", "bass", "melody"]
                        tracks_list = [stems_new[n] for n in order if n in stems_new]
                        from iimgen.midi_utils import write_midi
                        for t in tracks_list:
                            write_midi([t], plan.tempo, out_path / "stems" / f"{t.name.lower()}.mid")
                        write_midi(tracks_list, plan.tempo, out_path / "song.mid")
                        import json
                        with open(out_path / "plan.json", "w") as f:
                            json.dump(plan.to_dict(), f, indent=2)
                        with open(out_path / "lock.json", "w") as f:
                            json.dump(lock, f, indent=2)
                        st.session_state.current_run_id = out_run
                        st.success(f"Bar edit saved to **{out_run}**")
                        st.rerun()

    with tab_playback:
        st.subheader("Playback & download")
        run_id = st.session_state.current_run_id or (runs[0] if runs else None)
        if not run_id or not run_exists(run_id):
            st.info("Select a run in the sidebar or generate one.")
        else:
            # A/B quick switch: set current run to A or B
            col_a, col_b, _ = st.columns(3)
            with col_a:
                if st.button("Use A", key="play_a") and st.session_state.get("ab_run_a"):
                    st.session_state.current_run_id = st.session_state.ab_run_a
                    st.rerun()
            with col_b:
                if st.button("Use B", key="play_b") and st.session_state.get("ab_run_b"):
                    st.session_state.current_run_id = st.session_state.ab_run_b
                    st.rerun()

            run_path = get_run_path(run_id)
            midi_path = run_path / "song.mid"
            wav_path = run_path / "song.wav"
            st.caption(f"Run: **{run_id}**")

            if midi_path.exists():
                with open(midi_path, "rb") as f:
                    st.markdown("**MIDI player (in-browser)**")
                    render_midi_player(f.read(), f"play_{run_id}_song")

            if wav_path.exists():
                st.markdown("**WAV player (FluidSynth)**")
                st.audio(str(wav_path))
            else:
                st.info("No WAV for this run. (Optional) set a SoundFont in the sidebar to render WAV, or just use the in-browser MIDI player above.")

            stems_dir = run_path / "stems"
            if stems_dir.exists():
                st.divider()
                st.markdown("**Stem players**")
                for stem_name in ["harmony", "drums", "bass", "melody"]:
                    p = stems_dir / f"{stem_name}.mid"
                    if not p.exists():
                        continue
                    st.markdown(f"**{stem_name}**")
                    with open(p, "rb") as f:
                        render_midi_player(f.read(), f"play_{run_id}_{stem_name}", height=230)

            # Downloads
            if midi_path.exists():
                with open(midi_path, "rb") as f:
                    st.download_button("Download MIDI", f, file_name="song.mid", mime="audio/midi", key="dl_midi")
            if wav_path.exists():
                with open(wav_path, "rb") as f:
                    st.download_button("Download WAV", f, file_name="song.wav", mime="audio/wav", key="dl_wav")
            if stems_dir.exists():
                buf = io.BytesIO()
                with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                    for f in stems_dir.glob("*.mid"):
                        z.write(f, f.name)
                buf.seek(0)
                st.download_button("Download stems (zip)", buf, file_name="stems.zip", mime="application/zip", key="dl_stems")

            # Full run zip (everything needed)
            buf_all = io.BytesIO()
            with zipfile.ZipFile(buf_all, "w", zipfile.ZIP_DEFLATED) as z:
                for p in run_path.rglob("*"):
                    if p.is_file():
                        z.write(p, p.relative_to(run_path).as_posix())
            buf_all.seek(0)
            st.download_button(
                "Download everything (zip)",
                buf_all,
                file_name=f"run_{run_id}.zip",
                mime="application/zip",
                key="dl_all",
            )


if __name__ == "__main__":
    main()
