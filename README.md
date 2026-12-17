<p align="center">
  <img src="assets/logo.png" width="96" alt="LocalFlow Logo" />
</p>

<h1 align="center">LocalFlow v2.0.3</h1>

<p align="center">
  <strong>Local-first Windows voice dictation &amp; Wispr-style AI formatting</strong><br/>
  Tauri v2 (Rust) + Local Whisper (<code>distil-large-v3</code>) + Profile-Scoped Hotwords + Auto-Learning
</p>

<p align="center">
  <a href="https://github.com/santosh949/localflow/releases/latest"><strong>⬇ Download latest Windows installer (One-Click Windows Installer)</strong></a>
</p>

---

## Quick Start
1. Download **[`latest Windows installer`](https://github.com/santosh949/localflow/releases/latest)** and double-click to install.
2. Launch **LocalFlow** from Start Menu (opens to System Tray).
3. Open **Settings** from the tray icon → paste a free [Groq API key](https://console.groq.com) (optional backup key #2 + local **Ollama `qwen2.5:1.5b`** fallback included).
4. Hold **`Right Alt`** (or `Right Ctrl` / `F9`) anywhere, speak naturally, and release to paste. Press **`Esc`** while recording to cancel.

---

## 2.0.3 release candidate

- **Private dictation** in Settings keeps formatting local and skips history, edit learning and automatic clipboard use. A manual copy still uses the Windows clipboard.
- **Focus protection** checks the original window and focused UI Automation element again before paste. Unrecognized controls and password fields fall back to manual copy.
- **Escape** cancels recording or suppresses a pending paste. Processing already completed by a provider cannot be recalled.
- **Streaming** waits for a pause after ten seconds, caps chunks at twenty seconds and checks their sequence before pasting. Short dictations still finish on key release.
- **Windows runtime** includes Python and CPU speech support. For NVIDIA acceleration, quit LocalFlow, extract the matching release's optional LocalFlow-CUDA.zip into the installation folder (normally %LOCALAPPDATA%/LocalFlow), then restart. The archive contains runtime/Lib/site-packages/nvidia. The first model download needs internet.
- **Saved keys** migrate to Windows user encryption. Back up your configuration before downgrading.

### Reproducible checks

Run the following from the project root after installing development dependencies.
The speech test uses synthesized speech and a cached model directory containing model.bin.

~~~powershell
./scripts/speech-check.ps1 -Model C:\models\whisper-cpu -Device cpu
python scripts/check-package.py C:\builds\unpacked-LocalFlow
~~~

The package check starts an isolated service with model downloads disabled and tests access control and dashboard routes. It does not launch the desktop UI or modify user settings.

## What's New in v2.0
- **Fast-Speech & Accent Clarity (Zero Extra VRAM):**
  - **Lanczos-3 Anti-Aliased Audio Resampler** (`48 kHz → 16 kHz`) preserving crisp consonants (`s`, `t`, `k`, `f`, `th`) + `80 ms` chunk overlap.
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


## Windows development and distribution

Use Windows x64, Node 22, Rust stable with MSVC, the Windows SDK, WebView2 and uv.
A clean checkout needs network access for dependencies. The first speech model download
also needs internet. Existing model caches can be reused.

Run from the repository root in PowerShell.

```powershell
npm ci
uv python install 3.12.13
uv venv --python 3.12.13 sidecar/.venv
uv pip install --python sidecar/.venv/Scripts/python.exe -r sidecar/windows.lock pytest
$env:PYTHONPATH = "$PWD/sidecar"
sidecar/.venv/Scripts/python.exe -m pytest sidecar/tests -q
Remove-Item Env:PYTHONPATH
npm run build
cargo test --manifest-path src-tauri/Cargo.toml --locked
npm run tauri dev
```

For a release use a clean checkout. The runtime script refuses to overwrite an existing runtime.
The installer includes the CPU runtime. The optional -WithCuda flag builds a separate LocalFlow-CUDA.zip for NVIDIA users. Extract its runtime folder into the LocalFlow installation directory and restart the app.

```powershell
./scripts/prepare-runtime.ps1 -WithCuda
npm run package:windows
```

Before tagging, test the NSIS installer in a clean Windows account without system Python.
Check first-run model download, restart offline, microphone capture, cancellation during
an upload, pasting into the intended window, automatic learning, tray exit and upgrade.
The release workflow runs on version tags. Building locally does not publish anything.

## Data and upgrades

The desktop app starts its own loopback service on a per-launch port. Requests require
a fresh session credential. Keep the desktop and Python sources on the same version.
The new app encrypts existing Groq key fields in the per-user config with Windows DPAPI
on first start. Old versions cannot read the new fields. To roll back, re-enter keys
in the older app. Quit older instances before testing an upgrade.

Dictation history and vocabulary remain in local SQLite storage under %APPDATA%/LocalFlow.
Formatting with Groq sends text and vocabulary hints externally. Use local formatting to
avoid that path. Ollama and its model require separate setup. The desktop also checks GitHub
for releases. Clearing a key field in the UI leaves the stored key unchanged.
