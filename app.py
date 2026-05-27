"""
AI Music Generator — single-page Streamlit UI (fixed section order, pillar splice).

Run: streamlit run app.py
"""

import base64
import io
import json
import re
import tempfile
import zipfile
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from iimgen.app_state import (
    create_run_id,
    get_run_path,
    list_runs,
    load_lock,
    load_plan,
    run_exists,
    save_run,
)
from iimgen.render import check_fluidsynth, midi_to_wav
from iimgen.segmented_song import (
    PILLAR_ORDER,
    build_spliced_song,
    generate_full_spliced_song,
    regenerate_pillar_stems,
    reroll_pillar_and_resplice,
    save_pillar_stems,
    load_pillar_tracks_from_disk,
)

MIDI_PLAYER_BUNDLE = "https://cdn.jsdelivr.net/combine/npm/tone@14.7.58,npm/@magenta/music@1.23.1/es6/core.js,npm/html-midi-player@1.5.0"

PILLAR_LABELS = {
    "intro": "Intro",
    "verse": "Verse",
    "prechorus": "PreChorus",
    "chorus": "Chorus",
    "outro": "Outro",
}

# Partial pillar reroll: chords and bass are one choice (bass follows the chord plan).
PILLAR_PARTIAL_OPTIONS = ["Chords + bass", "Melody", "Drums"]
PILLAR_PARTIAL_TO_LABELS = {
    "Chords + bass": ["chords"],
    "Melody": ["melody"],
    "Drums": ["drums"],
}

def _slot_lengths_from_unique(intro: int, verse: int, pre: int, chorus: int, outro: int) -> list[int]:
    return [intro, verse, pre, chorus, verse, pre, chorus, outro]


def _format_run_choice(rid: str) -> str:
    lk = load_lock(rid)
    title = (lk.get("song_name") or "").strip()
    if title:
        return f"{title} — {rid}"
    return rid


def _run_tempo_bpm(run_id: str) -> int:
    lk = load_lock(run_id)
    snap = lk.get("config_snapshot") or {}
    g = snap.get("global") or {}
    if g.get("tempo") is not None:
        return int(g["tempo"])
    seg = lk.get("segmented_song") or {}
    g2 = (seg.get("base_config") or {}).get("global") or {}
    if g2.get("tempo") is not None:
        return int(g2["tempo"])
    try:
        return int(load_plan(run_id).tempo)
    except Exception:
        return 120


def _safe_html_id(s: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_]+", "_", s)[:80]


def _pillar_preview_midi_bytes(run_root: Path, pillar_id: str, tempo: int) -> bytes | None:
    """Merge pillar stem MIDIs into one multi-track MIDI for in-browser preview."""
    from iimgen.midi_utils import read_midi, write_midi

    pillar_dir = run_root / "pillars" / pillar_id
    if not pillar_dir.is_dir():
        return None
    order = ["harmony", "drums", "bass", "melody"]
    tracks = []
    for name in order:
        p = pillar_dir / f"{name}.mid"
        if not p.exists():
            continue
        trs, _ = read_midi(p, tempo_bpm=tempo)
        if trs:
            tracks.append(trs[0])
    if not tracks:
        return None
    with tempfile.NamedTemporaryFile(suffix=".mid", delete=False) as tf:
        out_path = Path(tf.name)
    try:
        write_midi(tracks, tempo, out_path)
        return out_path.read_bytes()
    finally:
        out_path.unlink(missing_ok=True)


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


def _disable_streamlit_text_input_spellcheck() -> None:
    """Browser spellcheck on ``st.text_input`` (e.g. song names); Streamlit has no API for this."""
    components.html(
        """
<script>
(function () {
  var doc = window.parent.document;
  if (!doc) return;
  doc.querySelectorAll('div[data-testid="stTextInput"] input').forEach(function (el) {
    el.spellcheck = false;
  });
})();
</script>
""",
        height=0,
    )


def _config_snapshot_from_plan(base_config: dict, plan) -> dict:
    import copy

    d = copy.deepcopy(base_config)
    g = d.setdefault("global", {})
    g["bars"] = plan.bars
    g["form"] = [
        {"name": s.name, "bars": s.end_bar - s.start_bar + 1} for s in plan.form
    ]
    return d


def main():
    st.set_page_config(page_title="AI Music Generator", layout="wide")
    if "current_run_id" not in st.session_state:
        st.session_state.current_run_id = None

    st.title("AI Music Generator")
    st.markdown(
        "Fixed order: **Intro → Verse → PreChorus → Chorus → Verse → PreChorus → "
        "Chorus → Outro**. Set **0** bars to skip a slot. The **second** Verse, "
        "PreChorus, and Chorus use the **same length** as the first (no extra fields). "
        "Each of the five pillars gets its **own chords**; the second block reuses "
        "that material with a light variation."
    )

    runs = list_runs()
    # Apply deferred Base run selection (cannot set rer_base after the rer_base selectbox exists).
    pending_sel = st.session_state.pop("pending_rer_base", None)
    if pending_sel is not None and runs:
        if pending_sel in runs:
            st.session_state.rer_base = pending_sel
        else:
            st.session_state.rer_base = runs[0]
    elif runs and "rer_base" not in st.session_state:
        st.session_state.rer_base = runs[0]

    soundfont_path = st.text_input(
        "SoundFont path (optional, for WAV)",
        value=st.session_state.get("soundfont_path", ""),
        key="soundfont_path",
    )

    col_key, col_tempo = st.columns(2)
    with col_key:
        key = st.text_input("Key", value="C:maj", help='e.g. "C:maj" or "G:min"')
    with col_tempo:
        tempo = st.number_input("Tempo (BPM)", min_value=40, max_value=200, value=120, step=1)

    song_name = st.text_input(
        "Song name (optional)",
        value="",
        key="song_name",
        help="Used as the run folder name (safe characters only; spaces become underscores). Leave empty for an auto id.",
    )

    st.subheader("Section lengths (bars, 0–16)")
    unique_defaults = [4, 8, 4, 8, 4]
    u_intro, u_verse, u_pre, u_chorus, u_outro = (
        int(st.number_input("Intro", 0, 16, unique_defaults[0], key="u_intro")),
        int(st.number_input("Verse", 0, 16, unique_defaults[1], key="u_verse")),
        int(st.number_input("PreChorus", 0, 16, unique_defaults[2], key="u_pre")),
        int(st.number_input("Chorus", 0, 16, unique_defaults[3], key="u_chorus")),
        int(st.number_input("Outro", 0, 16, unique_defaults[4], key="u_outro")),
    )
    lengths = _slot_lengths_from_unique(u_intro, u_verse, u_pre, u_chorus, u_outro)

    if sum(lengths) == 0:
        st.warning("At least one section must be longer than 0 bars.")

    if st.button("Generate full song", type="primary", disabled=sum(lengths) == 0):
        with st.spinner("Generating five pillars and splicing…"):
            try:
                plan, tracks, meta, base, pillar_tracks = generate_full_spliced_song(
                    key=key,
                    tempo=int(tempo),
                    slot_lengths=lengths,
                    device="auto",
                    require_models=False,
                    seed=None,
                )
            except Exception as e:
                st.exception(e)
                st.stop()

        name_arg = song_name.strip() or None
        run_id = create_run_id(name_arg)
        run_path = get_run_path(run_id)
        lock = {
            "seeds": {},
            "directives": [],
            "style_controls": {},
            "song_name": song_name.strip() or None,
            "segmented_song": {
                "slot_lengths": lengths,
                "pillar_plans": meta.get("pillar_plans", {}),
                "base_config": base,
            },
        }
        snap = _config_snapshot_from_plan(base, plan)
        save_run(run_id, plan, tracks, lock, config_dict=snap)
        save_pillar_stems(run_path, plan.tempo, pillar_tracks)
        st.session_state.current_run_id = run_id
        st.session_state.pending_rer_base = run_id

        sf = Path(soundfont_path).expanduser() if soundfont_path else None
        if sf and sf.exists():
            midi_path = run_path / "song.mid"
            wav_path = run_path / "song.wav"
            if midi_to_wav(midi_path, wav_path, sf):
                st.success(f"Run **{run_id}** — WAV rendered.")
            else:
                st.success(f"Run **{run_id}** — WAV render failed (MIDI saved).")
        else:
            st.success(f"Run **{run_id}** saved under `runs/{run_id}/`")
        st.rerun()

    st.divider()
    st.subheader("Reroll one pillar")
    st.caption(
        "Regenerates that pillar’s chords and stems, reloads the others from disk, "
        "and splices a **new** run. The run you just generated is selected below."
    )
    if not runs:
        st.info("Generate a song first — then you’ll see run IDs here.")
        rer_base = ""
    else:
        if st.session_state.get("rer_base") not in runs:
            st.session_state.rer_base = runs[0]
        rer_base = st.selectbox(
            "Base run",
            runs,
            key="rer_base",
            format_func=_format_run_choice,
            help="Folder under `runs/`. Titles come from Song name when you saved. After generate/reroll, the new run is selected.",
        )

    if runs and rer_base and run_exists(rer_base):
        tempo_pv = _run_tempo_bpm(rer_base)
        base_path = get_run_path(rer_base)
        with st.expander("Listen to each pillar before rerolling", expanded=True):
            st.caption(
                "Each clip is that pillar only (harmony + drums + bass + melody), "
                "as saved for this run. Pillars with 0 bars in your layout have no files."
            )
            pc = st.columns(5)
            for i, pid in enumerate(PILLAR_ORDER):
                with pc[i]:
                    st.markdown(f"**{PILLAR_LABELS[pid]}**")
                    blob = _pillar_preview_midi_bytes(base_path, pid, tempo_pv)
                    if blob:
                        eid = f"pv_{_safe_html_id(rer_base)}_{pid}"
                        render_midi_player(blob, eid, height=200)
                    else:
                        st.caption("—")

                    pdir = base_path / "pillars" / pid
                    if pdir.is_dir():
                        st.caption("Redo (partial)")
                        part_sel = st.multiselect(
                            "parts",
                            PILLAR_PARTIAL_OPTIONS,
                            default=[],
                            key=f"pparts_cb_{rer_base}_{pid}",
                            label_visibility="collapsed",
                            help="Chords + bass = new progression, harmony, and bass. Add Melody and/or Drums as needed.",
                        )
                        if st.button("Apply", key=f"papply_{rer_base}_{pid}"):
                            if not part_sel:
                                st.warning("Pick at least one part, or use Full regen.")
                            else:
                                regen_labels: list[str] = []
                                for choice in part_sel:
                                    regen_labels.extend(
                                        PILLAR_PARTIAL_TO_LABELS.get(choice, [])
                                    )
                                try:
                                    lock = load_lock(rer_base)
                                    seg = lock.get("segmented_song")
                                    if not seg or not seg.get("pillar_plans"):
                                        st.error("Missing pillar data in lock.")
                                        st.stop()
                                    base_cfg = seg["base_config"]
                                    slot_lengths = seg["slot_lengths"]
                                    pillar_tracks = load_pillar_tracks_from_disk(base_path)
                                    if pid not in pillar_tracks:
                                        st.error("No stems for this pillar.")
                                        st.stop()
                                    new_pd, new_pt = regenerate_pillar_stems(
                                        base_cfg,
                                        pid,
                                        seg["pillar_plans"][pid],
                                        pillar_tracks[pid],
                                        regen_labels,
                                        full_pillar=False,
                                        device="auto",
                                        require_models=False,
                                        seed=None,
                                    )
                                    seg["pillar_plans"][pid] = new_pd
                                    pillar_tracks[pid] = new_pt
                                    plan_full, stems_list, _meta = build_spliced_song(
                                        base_cfg,
                                        slot_lengths,
                                        seg["pillar_plans"],
                                        pillar_tracks,
                                    )
                                    snap = _config_snapshot_from_plan(base_cfg, plan_full)
                                    lock["config_snapshot"] = snap
                                    save_run(
                                        rer_base,
                                        plan_full,
                                        stems_list,
                                        lock,
                                        config_dict=snap,
                                    )
                                    save_pillar_stems(base_path, plan_full.tempo, pillar_tracks)
                                    st.success(f"Updated **{PILLAR_LABELS[pid]}** on this run.")
                                    st.rerun()
                                except Exception as e:
                                    st.exception(e)
                        if st.button("Full regen", key=f"pfull_{rer_base}_{pid}"):
                            try:
                                lock = load_lock(rer_base)
                                seg = lock.get("segmented_song")
                                if not seg or not seg.get("pillar_plans"):
                                    st.error("Missing pillar data in lock.")
                                    st.stop()
                                base_cfg = seg["base_config"]
                                slot_lengths = seg["slot_lengths"]
                                pillar_tracks = load_pillar_tracks_from_disk(base_path)
                                if pid not in pillar_tracks:
                                    st.error("No pillar to regen.")
                                    st.stop()
                                new_pd, new_pt = regenerate_pillar_stems(
                                    base_cfg,
                                    pid,
                                    seg["pillar_plans"][pid],
                                    pillar_tracks[pid],
                                    [],
                                    full_pillar=True,
                                    device="auto",
                                    require_models=False,
                                    seed=None,
                                )
                                seg["pillar_plans"][pid] = new_pd
                                pillar_tracks[pid] = new_pt
                                plan_full, stems_list, _meta = build_spliced_song(
                                    base_cfg,
                                    slot_lengths,
                                    seg["pillar_plans"],
                                    pillar_tracks,
                                )
                                snap = _config_snapshot_from_plan(base_cfg, plan_full)
                                lock["config_snapshot"] = snap
                                save_run(
                                    rer_base,
                                    plan_full,
                                    stems_list,
                                    lock,
                                    config_dict=snap,
                                )
                                save_pillar_stems(base_path, plan_full.tempo, pillar_tracks)
                                st.success(f"Full regen **{PILLAR_LABELS[pid]}**.")
                                st.rerun()
                            except Exception as e:
                                st.exception(e)

    rer_new_name = st.text_input(
        "New run name (optional, reroll only)",
        value="",
        key="rer_new_name",
        help="If set, the rerolled song is saved under this name (same rules as Song name). Empty = auto id.",
    )
    rer_pillar = st.selectbox(
        "Pillar",
        list(PILLAR_ORDER),
        format_func=lambda p: PILLAR_LABELS.get(p, p),
        key="rer_pillar",
    )
    if st.button("Reroll pillar → new run", disabled=not runs or not rer_base):
        base_path = get_run_path(rer_base)
        lock_path = base_path / "lock.json"
        if not lock_path.exists():
            st.error("No lock.json for that run.")
            st.stop()
        with open(lock_path) as f:
            lock = json.load(f)
        seg = lock.get("segmented_song")
        if not seg:
            st.error("That run was not built with this flow. Generate a new song.")
            st.stop()
        slot_lengths = seg["slot_lengths"]
        pillar_plans = seg["pillar_plans"]
        base_config = seg["base_config"]
        pillar_tracks = load_pillar_tracks_from_disk(base_path)
        if not pillar_tracks:
            st.error("No `pillars/` folder for that run.")
            st.stop()
        with st.spinner(f"Rerolling {PILLAR_LABELS.get(rer_pillar, rer_pillar)}…"):
            try:
                plan, tracks, meta, new_pt = reroll_pillar_and_resplice(
                    base_config,
                    slot_lengths,
                    pillar_plans,
                    pillar_tracks,
                    rer_pillar,
                    device="auto",
                    require_models=False,
                    seed=None,
                )
            except Exception as e:
                st.exception(e)
                st.stop()

        rer_name_arg = rer_new_name.strip() or None
        run_id = create_run_id(rer_name_arg)
        run_path = get_run_path(run_id)
        display_title = rer_new_name.strip() or lock.get("song_name")
        new_lock = {
            "seeds": {},
            "directives": [],
            "style_controls": {},
            "song_name": display_title or None,
            "segmented_song": {
                "slot_lengths": slot_lengths,
                "pillar_plans": meta.get("pillar_plans", pillar_plans),
                "base_config": base_config,
            },
        }
        snap = _config_snapshot_from_plan(base_config, plan)
        save_run(run_id, plan, tracks, new_lock, config_dict=snap)
        save_pillar_stems(run_path, plan.tempo, new_pt)
        st.session_state.current_run_id = run_id
        st.session_state.pending_rer_base = run_id

        sf = Path(soundfont_path).expanduser() if soundfont_path else None
        if sf and sf.exists():
            if midi_to_wav(run_path / "song.mid", run_path / "song.wav", sf):
                st.success(f"New run **{run_id}** (WAV ok).")
            else:
                st.success(f"New run **{run_id}** (WAV failed).")
        else:
            st.success(f"New run **{run_id}**")
        st.rerun()

    st.divider()
    st.subheader("Playback & download")
    run_id = st.session_state.current_run_id or (runs[0] if runs else None)
    if not run_id or not run_exists(run_id):
        st.info("Generate a song above. Files live in `runs/<run_id>/`.")
    else:
        run_path = get_run_path(run_id)
        lk = load_lock(run_id)
        disp = (lk.get("song_name") or "").strip()
        title_line = f"**{disp}** — " if disp else ""
        st.info(f"{title_line}**Run folder:** `{run_id}` — `{run_path}`")
        midi_path = run_path / "song.mid"
        wav_path = run_path / "song.wav"
        if midi_path.exists():
            with open(midi_path, "rb") as f:
                st.markdown("**Full mix (MIDI)**")
                render_midi_player(f.read(), f"play_{run_id}_song")
        stems_dir = run_path / "stems"
        if stems_dir.exists():
            for stem_name in ["harmony", "drums", "bass", "melody"]:
                p = stems_dir / f"{stem_name}.mid"
                if not p.exists():
                    continue
                st.markdown(f"**{stem_name}**")
                with open(p, "rb") as f:
                    render_midi_player(f.read(), f"play_{run_id}_{stem_name}", height=220)
        if wav_path.exists():
            st.audio(str(wav_path))
        elif soundfont_path:
            p = Path(soundfont_path).expanduser()
            ok, msg = check_fluidsynth(p)
            if not ok:
                st.caption(msg)

        if midi_path.exists():
            with open(midi_path, "rb") as f:
                st.download_button("Download song.mid", f, file_name="song.mid", mime="audio/midi")
        if wav_path.exists():
            with open(wav_path, "rb") as f:
                st.download_button("Download song.wav", f, file_name="song.wav", mime="audio/wav")
        if stems_dir.exists():
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                for f in stems_dir.glob("*.mid"):
                    z.write(f, f.name)
            buf.seek(0)
            st.download_button("Download stems (zip)", buf, file_name="stems.zip", mime="application/zip")
        buf_all = io.BytesIO()
        with zipfile.ZipFile(buf_all, "w", zipfile.ZIP_DEFLATED) as z:
            for p in run_path.rglob("*"):
                if p.is_file():
                    z.write(p, p.relative_to(run_path).as_posix())
        buf_all.seek(0)
        st.download_button(
            "Download full run (zip)",
            buf_all,
            file_name=f"run_{run_id}.zip",
            mime="application/zip",
        )

    _disable_streamlit_text_input_spellcheck()


if __name__ == "__main__":
    main()
