# Changelog

All notable changes to Skyslamp Whisper are documented here.

## [1.0.0] — 2026-12-30

First public release. Based on the private 0.6.x fork of
[WhisperWriter](https://github.com/savbell/whisper-writer) (GPL-3.0).

### Added

- **Local speech recognition by default** via
  [transcribe.cpp](https://github.com/handy-computer/transcribe.cpp) and GGUF
  models running in-process (CPU, Vulkan, CUDA, Metal; automatic fallback).
- **Model manager** in Settings → Model: download, verify (SHA-256), select and
  delete local models with live progress and cancellation.
- Model catalog: **GigaAM v4** (default, Russian + English), **GigaAM v3**
  (Russian, the model used in Hex), **Parakeet v3** (25 languages),
  **Qwen3-ASR 0.6B** (30 languages) and **Whisper large-v3-turbo** (99 languages
  plus EN translation).
- Missing-model prompt on startup and on the first dictation, with one-click
  download and optional proxy support for Hugging Face.
- **System requirements and speed in every model card** (VRAM on GPU / RAM on
  CPU, relative speed for GPU and CPU) plus a live "your hardware" line in
  Settings → Model (detected CPU/GPU, shared memory of integrated graphics).
  Automatic CPU fallback when a GPU is missing, a driver fails, or VRAM is too
  small for the selected model.
- Background model warm-up so the first dictation does not pay GPU kernel
  compilation.
- **Sound cue system**: all seven original Skyslamp melody fragments restored
  (`start`, `stop`, `transcribe`, `finished`, `pause`, `cancel`, `empty/beep`),
  with a master switch, volume slider, per-event toggles and ▶ preview buttons
  in Settings → Sounds. `start`, `finished` and `cancel` are enabled by default;
  `transcribe` is off by default because on short phrases local recognition
  finishes before its 1 s cue ends. Stereo melody masters are kept in
  `assets/sounds/masters/`.
- **Help guide (Справка)**: a dark visual guide built around an annotated
  screenshot of the real status bar — arrows and callout bubbles explain every
  control, with a dynamic Windows clipboard-history tip at the bottom. Generated
  by `scripts/make_help_guide.py` in RU and EN; opens automatically on first
  launch and from the tray menu («Справка»). Hover hints on status-bar buttons
  now appear in 180 ms instead of the OS default (~700 ms).
- **Windows clipboard history helper**: a one-time tip (with a button opening
  `ms-settings:clipboard`) when clipboard history is off, plus a permanent status
  row with «Open Windows Settings» / «Check» in Settings → Misc and a callout in
  Справка. Skyslamp never reads the clipboard.
- **EN routes to Whisper large-v3-turbo locally**: both the RU model (e.g. GigaAM
  v4) and the translation model can stay downloaded together; the RU/EN pill is
  highlighted while the translation model is missing, clicking EN offers the
  download, and EN switches on automatically once it is installed.
- **Personal glossary** (`model_options.common.glossary`, Settings → API):
  comma-separated terms and `heard=preferred` pairs (e.g. `клауд=Claude`)
  applied with every backend. Parakeet uses vocabulary biasing, Whisper/Qwen3/API
  get terms in the prompt, and all results (including GigaAM) get an instant
  deterministic whole-word spelling correction (~0 ms).
- **Dictation history**: the last 200 transcriptions are stored locally in
  `history.jsonl` (git-ignored); the tray submenu «История диктовок» copies any
  of the recent entries back to the clipboard and can clear the history.
- Separate **API** settings tab for the optional Groq / OpenAI / compatible
  backend, with the existing best-of-N reliability guard and Groq quota panel.
- Automated tests for model catalog/download/verification, backend dispatch,
  secret scanning and configuration defaults; GitHub Actions CI.
- Fresh Skyslamp Whisper branding: original logo, icon, splash and wordmark.

### Changed

- Renamed the application, executable, package, tray menu, logs and docs from
  WhisperWriter to **Skyslamp Whisper**.
- Local mode is the default (`model_options.use_api: false`); the cloud API is
  opt-in.
- API key moved to `API_KEY.txt` (git-ignored); `src/config.yaml` is git-ignored
  with a tracked `src/config.example.yaml`.
- Settings window now has six tabs: Model, API, Recording, Post-processing,
  Sounds, Misc.
- Generic default prompts instead of a private business context.

### Removed

- Hard-coded API keys and the plaintext key file from distribution artifacts.
- Hard-coded local proxy address from the default config.
- Personal site link and internal/personal notes from the public source tree.
- Unused demo GIFs, design handoff files, old build archives and test recordings.
