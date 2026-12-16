<p align="center">
  <img src="assets/logo.png" width="96" alt="LocalFlow Logo" />
</p>

<h1 align="center">LocalFlow v2.0</h1>

<p align="center">
  <strong>Local-first Windows voice dictation &amp; Wispr-style AI formatting</strong><br/>
  Tauri v2 (Rust) + Local CUDA Whisper (<code>distil-large-v3</code>) + Profile-Scoped Hotwords + Auto-Learning
</p>

<p align="center">
  <a href="https://github.com/santosh949/localflow/releases/latest"><strong>⬇ Download LocalFlow_2.0.0_x64-setup.exe (One-Click Windows Installer)</strong></a>
</p>

---

## Quick Start (30 Seconds)
1. Download **[`LocalFlow_2.0.0_x64-setup.exe`](https://github.com/santosh949/localflow/releases/latest)** and double-click to install.
2. Launch **LocalFlow** from Start Menu (opens to System Tray).
3. Open **Settings** from the tray icon → paste a free [Groq API key](https://console.groq.com) (optional backup key #2 + local **Ollama `qwen2.5:1.5b`** fallback included).
4. Hold **`Right Alt`** (or `Right Ctrl` / `F9`) anywhere, speak naturally, and release to paste. Press **`Esc`** while recording to cancel.

---

## What's New in v2.0
- **Fast-Speech & Accent Clarity (Zero Extra VRAM):**
  - **Lanczos-3 Anti-Aliased Audio Resampler** (`48 kHz → 16 kHz`) preserving crisp consonants (`s`, `t`, `k`, `f`, `th`) + `160 ms` chunk overlap.
  - **`180 ms` VAD Silence Padding** between Silero speech segments so rapid speech doesn't smear word boundaries.
  - **Profile-Scoped `hotwords`:** Biases `faster-whisper` toward dev jargon (`FastAPI`, `kubectl`, `useEffect`, etc.) in `Code` apps while keeping `Chat`/`Email` natural.
- **Wispr-Style Formatting Upgrades:**
  - Smarter over-deletion guard that allows spelled-out tech acronyms (`"fast a p i"` → `FastAPI`) and hesitation removal without reverting to raw text.
  - Auto-paragraphing for 3+ sentences, spoken `"new line"` / `"new paragraph"`, list formatting, and `<think>` tag stripping.
- **Reworked 3-Edit Auto-Learning (UIA + Span Isolation):**
  - Uses **Windows UI Automation** (`IUIAutomation`) to read edits in modern apps (Chrome, VS Code, Electron, Discord, Slack, Office).
  - Isolates only the newly pasted span so existing text in your email/chat never breaks learning.
  - Promotes after **3 edits** (`1/3 → 2/3 → 3/3`), visible in **Vocabulary → Auto-Learning**, plus 1-click **Fix & Teach** directly in **History**.
- **Built-In Update Notifier:** Automatically checks GitHub `releases/latest` and shows an in-app update banner when a newer release drops.

---

## Developer Commands & Rollback
```powershell
# Run sidecar tests
cd sidecar
.\.venv\Scripts\python.exe -m pytest -q

# Run Rust tests
cd ..\src-tauri
cargo test --quiet

# Build Windows installer
cd ..
npm run tauri build
```

Git rollback tags: `v1-baseline`, `v2-phase1`, `v2-phase2`, `v2-phase3`, `v2-final`, `v2.0.0`.
