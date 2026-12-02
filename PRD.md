# Product Requirements Document (PRD): LocalFlow (Production-Grade Local Wispr Flow Alternative)

**Version:** 1.1 (Locked Spec)  
**Date:** 2026-12-02  
**Scope:** Personal daily driver + GitHub/LinkedIn portfolio showcase (English-only)  
**Target OS:** Windows 11 (x64)  
**Target Hardware Baseline:** NVIDIA RTX 2050 (4 GB VRAM), ~8 GB System RAM  

---

## 1. Problem & Goal

### Problem
Cloud voice-dictation tools (like Wispr Flow) impose strict usage caps/rate limits on heavy daily users, locking users out for days when exceeded, and introduce cloud dependency and recurring cost.

### Goal
Build **LocalFlow**, a production-grade, local-first Windows voice dictation and AI text-formatting desktop application that matches Wispr Flow's speed (<700 ms end-to-end latency for typical utterances), formatting quality (filler removal, punctuation, self-corrections, app-aware tone), and seamless "press hotkey → speak → text appears at cursor" UX—with **zero usage limits**.

---

## 2. Target Hardware & Resource Budget

Because the baseline machine has **4 GB VRAM** and **~7.65 GB RAM**, memory management is a first-class requirement:

| Component | Budget | Notes |
| :--- | :--- | :--- |
| **STT Model (GPU/CUDA)** | ≤ 1.8 GB VRAM | `Parakeet TDT 0.6B` (`int8` via `sherpa-onnx`) |
| **Formatting LLM (GPU or Hybrid)** | ≤ 1.5 GB VRAM (or 0 MB in Cloud Hybrid) | `Qwen2.5-1.5B-Instruct` (`Q4_K_M` via `llama.cpp` / Ollama) |
| **Combined Peak VRAM** | **≤ 3.3 GB VRAM** | Leaves ~700 MB headroom for Windows DWM / display |
| **Idle System RAM** | ≤ 150 MB (UI) + ~1.5 GB (models loaded) | Avoid heavy Electron; use Tauri or lean PySide6 |

---

## 3. Core User Experience (The "Wispr" Loop)

1. **Trigger:** User presses and holds (Push-to-Talk, e.g., `Ctrl + Space` or `Right Alt`) or toggles (Hands-Free mode) a global hotkey from *any* Windows application.
2. **Visual & Audio Feedback:**
   - A minimal, non-focus-stealing floating pill HUD appears near the bottom-center of the active screen showing live audio waveform / listening state.
   - Optional subtle chime on start/stop.
3. **Streaming Capture + VAD:**
   - Microphone audio (16 kHz mono PCM) is captured in memory via WASAPI / `sounddevice`.
   - `silero-vad` trims leading/trailing silence and detects speech segments in real time.
4. **Local Transcription (STT):**
   - Audio is transcribed locally with zero rate limits.
5. **AI Formatting & Context Polishing:**
   - Active window metadata (`GetForegroundWindow` → process name + window title) determines formatting profile (e.g., *Code/Terminal*, *Chat/Slack/Discord*, *Email/Document*, *Default*).
   - Formatting engine removes filler words ("um", "uh", "like"), resolves spoken self-corrections ("let's meet at 3—actually make it 4"), applies punctuation/casing, and formats lists/paragraphs.
   - Custom dictionary / snippet replacements are applied (e.g., technical terms, names, email shortcuts).
6. **Zero-Friction Text Injection:**
   - Original clipboard is backed up, formatted text is placed on clipboard, `SendInput` (`Ctrl + V`) pastes into the active cursor, and original clipboard is restored safely after paste confirmation (polling `GetClipboardSequenceNumber()` with timeout fallback, never a blind sleep).
   - Fallback: direct Unicode `SendInput` (`KEYEVENTF_UNICODE`) for apps/terminals where `Ctrl + V` behaves differently (configurable per-app).

---

## 4. Functional Requirements

### 4.1 Speech-to-Text (STT) Engine
- **Primary Engine (English-Only, Speed & VRAM Champion):** `sherpa-onnx` running **NVIDIA Parakeet TDT 0.6B v2 (English `int8`)** on CUDA (with CPU fallback).
  - *Why:* ~1.2–1.8 GB VRAM, non-autoregressive Transducer architecture, sub-300 ms inference for typical utterances, high English accuracy.
- **Voice Activity Detection:** `silero-vad` (CPU, <2 ms/frame) to prevent hallucinations on silence and trim dead air.

### 4.2 AI Text Formatting & Cleanup Pipeline
- **Stage 1 — Deterministic Fast Pass (<5 ms):**
  - Custom dictionary & phrase/snippet expansion (SQLite-backed).
  - Basic whitespace/normalization.
- **Stage 2 — Tone, Question & List Formatting (Hybrid: Ultra-Fast Cloud + Local Fallback):**
  - **Primary Formatter (Speed + Intelligence):** **Groq API** (`llama-3.1-8b-instant` or `llama-3.3-70b-versatile`, ~100–200 ms latency, 0 MB local VRAM) — handles subtle tone cues, question detection (`?`), and structured bullet/numbered lists accurately.
  - **100% Local Offline Fallback:** `Qwen2.5-1.5B-Instruct` (`Q4_K_M`, ~1.2 GB VRAM) via local `llama.cpp` server / Ollama when offline or if cloud key is unset.
  - **Strict Formatting Contract:** `temperature = 0.0–0.1`, zero conversational filler, output *only* final formatted text.
  - **Raw Mode Toggle:** Bypass LLM completely for literal transcription when desired.
- **Core Formatting Capabilities:**
  - **Tone & Question Detection:** Understands intent/tone (e.g., spoken question → proper `?` phrasing; assertive statement → clean declarative; casual vs formal).
  - **Automatic List Structuring:** Detects enumerated or sequential items (`"first..., second..."`, `"buy milk eggs bread"`) and formats as clean numbered (`1. 2. 3.`) or bulleted (`- `) lists.
  - **Filler & Self-Correction Cleanup:** Strips `um`, `uh`, `like`, and resolves mid-sentence corrections (`"meet at 3—actually make it 4"` → `"Meet at 4."`).
  - **App-Aware Tone Profiles** (via Win32 `GetForegroundWindow`):
    - *IDE / Terminal* (`Code.exe`, `WindowsTerminal.exe`, `Cursor.exe`): Preserve exact technical casing/identifiers, concise.
    - *Chat* (`Slack.exe`, `Discord.exe`, `Teams.exe`, `WhatsApp.exe`): Casual punctuation, natural chat flow.
    - *Email / Docs* (`OUTLOOK.EXE`, `WINWORD.EXE`, browser Gmail/Docs): Proper paragraphs, formal punctuation.

### 4.3 Desktop App, UI & System Integration
- **System Tray App:** Runs silently at Windows startup; quick toggle for mic device, STT/LLM mode, Raw vs Formatted mode, pause/resume.
- **Floating Pill HUD:**
  - Always-on-top, `WS_EX_NOACTIVATE` (never steals focus from the user's active window).
  - States: *Listening (live waveform)* → *Processing* → *Done / Error*.
- **Settings & History Dashboard:**
  - Local SQLite history of recent transcriptions (searchable, 1-click copy, audio retry if needed).
  - Custom Dictionary (proper nouns, jargon, phonetic corrections) & Voice Snippets (trigger phrase → expanded block).
  - Per-app formatting rules & hotkey customization (Push-to-Talk vs Toggle).

---

## 5. Non-Functional Requirements

| Metric | Target |
| :--- | :--- |
| **End-to-End Latency** (hotkey release → text pasted, ≤10s speech) | **< 700 ms** (local GPU), **< 400 ms** (raw/deterministic) |
| **Idle RAM (UI + Tray)** | **< 50 MB** (Tauri) / < 150 MB (PySide6) |
| **Peak VRAM (STT + Local LLM)** | **< 3.5 GB** (strictly within 4 GB RTX 2050) |
| **Cold Start Time** | < 3 seconds (models preloaded in background daemon) |
| **Privacy** | 100% offline capable; zero telemetry; audio buffered in RAM only (not written to disk unless user enables debug/retry) |
| **Reliability** | Never corrupt user's clipboard; handle UAC/elevated windows gracefully with clear status warning |

---

## 6. Recommended Technical Architecture

### Option A (Recommended for Production): Tauri (Rust) + Local Python AI Sidecar
- **Frontend / Shell (Tauri + Rust):**
  - Global low-level keyboard hook (`SetWindowsHookEx` / `RegisterHotKey`) — 1–5 ms latency, zero Python GIL jitter.
  - Floating Pill HUD (WebView2 with `WS_EX_NOACTIVATE`, ~15–30 MB idle RAM).
  - Active window detection (`GetForegroundWindow` + `GetWindowThreadProcessId`).
  - Safe clipboard backup + `SendInput` (`Ctrl+V`) + `GetClipboardSequenceNumber()` restore.
- **AI Inference Sidecar (Python FastAPI / Local WebSocket):**
  - `sounddevice` (WASAPI) + `silero-vad`.
  - `sherpa-onnx` (`Parakeet TDT 0.6B int8`) + optional `faster-whisper`.
  - `llama-cpp-python` / Ollama (`Qwen2.5-1.5B-Instruct Q4_K_M`) + SQLite dictionary/history.
  - Persistent background process so models stay warm in VRAM.

### Option B (Fastest V1 Prototype): Pure Python + `PySide6`
- Single-language codebase; faster to iterate V1, slightly higher idle RAM (~80–150 MB) and requires careful threading to avoid GIL jitter during `SendInput`.

---

## 7. Phased Delivery Plan

### Phase 1 — Core Dictation Loop (MVP)
- Global hotkey (Push-to-Talk + Toggle) + WASAPI audio capture + `silero-vad`.
- Local `sherpa-onnx` (`Parakeet TDT 0.6B int8`) transcription.
- Safe clipboard backup/paste/restore (`SendInput`) + minimal floating pill HUD.
- *Exit Criteria:* Speak a 5-second sentence in Notepad/VS Code, release hotkey, accurate text appears in <500 ms.

### Phase 2 — Wispr-Grade Formatting & Context
- Integrate local `Qwen2.5-1.5B-Instruct` (`llama.cpp` / Ollama) with strict formatting prompt.
- Implement active-window detection (`GetForegroundWindow`) + app-aware tone profiles (Code, Chat, Email, Default).
- Add SQLite Custom Dictionary & Snippets + optional Hybrid Cloud LLM toggle.
- *Exit Criteria:* Filler words removed, self-corrections resolved, lists formatted, VRAM stays ≤ 3.5 GB.

### Phase 3 — Production Polish & Reliability
- System tray + Settings & History UI + mic selector + latency profiler.
- Edge-case hardening: elevated/admin target windows, terminal paste (`Shift+Ctrl+V` / Unicode `SendInput`), multi-monitor pill positioning, VRAM/OOM watchdog.
- Windows installer + auto-start on login.

---

## 8. Locked Decisions
1. **Desktop Stack:** **Tauri (Rust)** for native speed (low-level Win32 hotkey, `cpal` audio / `SendInput` paste, `GetForegroundWindow`, 15–30 MB floating pill) + warm local inference worker (`sherpa-onnx` Parakeet TDT 0.6B v2).
2. **Languages:** **English-only** (`Parakeet TDT 0.6B v2 int8`).
3. **Trigger:** **Both** — Long-press Push-to-Talk (hold to speak, release to paste) + Toggle mode.
4. **Formatting:** **Hybrid** — Local STT (unlimited) + **Groq** fast LLM (~150 ms) for tone/question/list formatting + **100% local `Qwen2.5-1.5B` offline fallback**, with auto-detected app profiles.
