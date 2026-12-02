<p align="center">
  <img src="assets/logo.png" width="96" alt="LocalFlow Logo" />
</p>

<h1 align="center">LocalFlow</h1>

<p align="center">
  <strong>Local-first, production-grade Windows voice dictation & AI formatting</strong><br/>
  Tauri v2 (Rust) + Local CUDA Whisper (<code>distil-large-v3</code>) + Tone/List Formatting (Groq + Ollama offline fallback)
</p>

---

## Download & Run (End Users)
1. Go to **[Releases](../../releases/latest)** and download **`LocalFlow_0.1.0_x64-setup.exe`** (or run `setup.ps1` if cloning from source).
2. Double-click to install and launch — opens in **< 1 second**.
3. Open **Settings** from the System Tray → paste your free [Groq API key](https://console.groq.com) (optional backup key #2 supported for 2,000 req/day).
4. Hold **`Right Alt`** in any app, speak, and release to paste at your cursor.

## Key Features
- **Zero Usage Caps on Speech-to-Text:** Runs `faster-whisper` (`distil-large-v3` `int8_float16`) locally on NVIDIA CUDA (or CPU fallback) with Silero VAD.
- **Tone, Question & List Formatting:** Formats spoken enumerations into numbered/bulleted lists, detects questions (`?`), and adapts tone to the active app (`Code`, `Chat`, `Email`, `Default`) via Groq (`qwen/qwen3.8-27b`) with automatic **Ollama (`qwen2.5:1.5b`)** offline fallback.
- **Native Rust Speed (~211 MB total RAM):** Win32 `WH_KEYBOARD_LL` hotkey (Hold = Push-to-Talk, Double-Tap = Hands-Free), `cpal` 16 kHz WASAPI audio, UI Automation textbox detection (expands a Preview + Copy card when no textbox is focused), and `SendInput` cursor paste.
- **Voice Studio & Analytics:** GitHub-style 16-week word heatmap, talking speed (WPM), top words, live tone sandbox, custom dictionary/snippets, mute-while-recording, sound chimes, and start-on-login.

## First-Time Setup Time (New Users)
- **App Launch (after setup):** `< 1 second`
- **One-Time Dependency & Model Download:**
  - Python + CUDA runtime libs (`~1.3 GB`): ~1–3 mins on 100 Mbps
  - Whisper `distil-large-v3` (`~750 MB`, auto-downloaded on first run): ~1 min
  - *(Optional Offline LLM)* Ollama + `qwen2.5:1.5b` (`~986 MB`): ~1–2 mins
  - **Total first-time setup:** **~2–4 mins** (or ~4–6 mins with optional offline Ollama).

## Build From Source
```powershell
git clone https://github.com/santosh949/localflow.git
cd localflow
.\setup.ps1
```

## License
[MIT](LICENSE)
