# MVP finish checklist (IIMGen)

This file lists the remaining **concrete steps** to ship the MVP you described:

- Inputs: **tempo, key, chords** (manual) with an option to **auto-generate chords**
- Generate: **drums, bass, chords/harmony, melody** as separate MIDI files (+ combined song)
- Iterate: **regenerate any stem** until satisfied
- Listen: **hear MIDI in the app** with minimal setup
- Export: **download all files** when done

Scoring:
- **Difficulty**: 1 (easy) → 5 (hard)
- **Risk**: 1 (low) → 5 (high likelihood of blockers/unknowns)

---

## What’s already implemented

- **Run system**: each generation creates `runs/<run_id>/` with `song.mid`, `plan.json`, `lock.json`, and `stems/*.mid`.
- **Stem regeneration**: regenerate any subset of stems into a new run.
- **Downloads**: individual `song.mid`, optional `song.wav`, stems zip.
- **(Optional) WAV playback**: if FluidSynth + a SoundFont are configured.

---

## Remaining work (atomic tasks)

Each item below is **one concrete task**. Difficulty/Risk use the 1–5 scales defined above.

### Simple inputs flow (UX)

- [ ] **Rename tabs so “MVP (simple)” is first and clearly labeled as default** — Difficulty 1, Risk 1  
- [ ] **Hide or visually de‑emphasize the “Config” tab as “Advanced (YAML)”** — Difficulty 1, Risk 1  
- [ ] **Add validation for the key field to enforce formats like `C:maj` / `A:min` and show a clear error message** — Difficulty 2, Risk 2  
- [ ] **Add validation for manual chord strings (e.g. `C:maj`, `Am:min`) and show which entries are invalid** — Difficulty 2, Risk 2  
- [ ] **Add validation for bars and time signature (e.g. `4/4`) and show a friendly error if parsing fails** — Difficulty 2, Risk 2  
- [ ] **Show a short inline description under the MVP inputs explaining the full flow (generate → listen → regen → download)** — Difficulty 1, Risk 1  

### In‑browser MIDI playback

- [ ] **Ensure the combined `song.mid` is rendered through the in‑browser MIDI player in the MVP tab** — Difficulty 2, Risk 2  
- [ ] **Ensure each stem (`harmony.mid`, `drums.mid`, `bass.mid`, `melody.mid`) is playable via its own in‑browser MIDI player** — Difficulty 2, Risk 2  
- [ ] **Add a short note explaining that only one MIDI player can play at a time** — Difficulty 1, Risk 1  
- [ ] **Handle the case where the MIDI player CDN scripts fail to load (e.g. show a warning and fall back to download‑only)** — Difficulty 3, Risk 3  

### Stem regeneration from listening screen

- [ ] **Add a stem dropdown (`melody`, `drums`, `bass`, `harmony`) near the stem players in the MVP tab** — Difficulty 1, Risk 1  
- [ ] **Wire that dropdown into a regenerate button that calls `regenerate_song` with `only_instruments=[selected_stem]`** — Difficulty 2, Risk 2  
- [ ] **Add an option to regenerate with a specific seed (per‑stem) in the MVP tab** — Difficulty 2, Risk 2  
- [ ] **Add a “shuffle” mode that regenerates a stem without specifying a seed (pure random)** — Difficulty 2, Risk 2  
- [ ] **After regeneration, automatically switch the UI to the new run and show a success message that names both base and new run IDs** — Difficulty 1, Risk 1  

### Download everything export

- [ ] **Create a zip export that includes `song.mid`, `plan.json`, `lock.json`, `stems/*.mid`, and `song.wav` (if present) for the current run** — Difficulty 1, Risk 1  
- [ ] **Add a “Download everything (zip)” button in the Playback tab wired to that zip export** — Difficulty 1, Risk 1  
- [ ] **Inside the zip, include a small `README.txt` explaining each file (song, stems, plan, lock)** — Difficulty 2, Risk 2  
- [ ] **Optionally serialize `config_snapshot` from `lock.json` back to a `config.yaml` and include it in the zip** — Difficulty 3, Risk 3  

### Chord UX (manual vs auto)

- [ ] **For manual chords, accept both comma‑separated and newline‑separated chord lists and normalize them into a list** — Difficulty 1, Risk 1  
- [ ] **Display how many bars the manual chord progression will cover given the current bar count** — Difficulty 2, Risk 2  
- [ ] **Show a preview of the normalized chord list (e.g. `Bar 1: C:maj, Bar 2: Am:min, ...`) before generation** — Difficulty 3, Risk 2  
- [ ] **For auto chords, expose a prompt text box that is interpolated with `{key}` and `{bars}` and passed to the chord model** — Difficulty 2, Risk 2  
- [ ] **Add a “style” helper hint (e.g. example prompts like “jazzy”, “sad”, “aggressive”) near the chord prompt field** — Difficulty 1, Risk 1  
- [ ] **Add a dedicated “Regenerate chords (new run)” button that reuses other settings but only changes chords and dependent stems** — Difficulty 3, Risk 3  

### QA: end‑to‑end paths

- [ ] **Test: manual chords flow — generate → listen to song and stems → regenerate melody → listen → download everything zip** — Difficulty 2, Risk 2  
- [ ] **Test: auto chords flow — generate → listen → regenerate chords into a new run → verify harmony/bass/melody follow the new chords** — Difficulty 3, Risk 3  
- [ ] **Test: app behavior when there are no prior runs (MVP tab and Playback tab show helpful empty‑state messages)** — Difficulty 2, Risk 2  
- [ ] **Test: behavior when the stems directory is missing or incomplete (app should handle missing stem files gracefully)** — Difficulty 3, Risk 3  
- [ ] **Test: behavior when chord strings are invalid (ensure validation catches and explains, rather than crashing)** — Difficulty 2, Risk 3  
- [ ] **Test: behavior when offline or when MIDI player CDN is unreachable (MIDI playback fails gracefully, downloads still work)** — Difficulty 3, Risk 4  

### Packaging and “how to run”

- [ ] **Verify `pip install -e .` works on a clean environment (Python 3.11+)** — Difficulty 2, Risk 2  
- [ ] **Add an “MVP quickstart” section to `README.md` that shows `pip install -e .` and `streamlit run app.py`** — Difficulty 1, Risk 1  
- [ ] **Add a `requirements.txt` mirroring the dependencies needed to run the app (for non‑editable installs)** — Difficulty 2, Risk 2  
- [ ] **Optionally add a simple `Makefile` with a `make app` target that runs the Streamlit app** — Difficulty 2, Risk 2  

---

## Optional (nice-to-haves after MVP)

- **Better stem mixing preview** (mute/solo, simple volume sliders): Difficulty 3/5, Risk 3/5
- **Chord editor UI** (grid per bar): Difficulty 4/5, Risk 3/5
- **True model-driven melody/drums/bass** (Orpheus actual generation): Difficulty 5/5, Risk 5/5

