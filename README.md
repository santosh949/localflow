# LocalFlow 2

Local-first Windows voice dictation & app-aware formatting built with **Tauri v2 (Rust)**, **React/TypeScript**, and a **FastAPI + faster-whisper** sidecar.

## Architecture
- **Rust Shell (`src-tauri/src/`):** Global low-level keyboard hook (`WH_KEYBOARD_LL`, `Esc` cancel), WASAPI mic capture with Lanczos-3 anti-aliased 48k→16k resampling, UI Automation foreground context & focused text reader, and Win32 `SendInput` paste.
- **Python Sidecar (`sidecar/`):** Silero VAD (`180 ms` inter-segment padding), `faster-whisper` (`distil-large-v3` `int8_float16` on CUDA or `distil-small.en` CPU fallback) with profile-scoped `hotwords`, Groq primary + Ollama local formatting, and SQLite persistence.
- **Auto-Learning (3-Edit Promotion):** Tracks post-paste edits in modern apps via Windows UIA (`read_focused_text()`), isolates only the pasted span, promotes corrections at `3/3` edits (or 1-click via History **Fix & Teach**), and feeds learned words straight into STT `hotwords`.

## Commands
- Frontend build: `npm run build`
- Sidecar tests: `cd sidecar && .\.venv\Scripts\python.exe -m pytest -q`
- Rust tests: `cd src-tauri && cargo test --quiet`

## Git Rollback Tags
- `v1-baseline` — original baseline before improvements
- `v2-phase1` — Lanczos-3 resampling, VAD padding, `hotwords` + decoding tuning
- `v2-phase2` — profile-scoped tech-vs-general disambiguation
- `v2-phase3` — UIA span-isolated 3-edit auto-learning backend
- `v2-final` — UI fixes, `Esc` cancel, and README

Rollback any time: `git reset --hard <tag>`
