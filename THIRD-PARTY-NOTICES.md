# Third-party notices

Skyslamp Whisper is licensed under **GNU GPL v3.0** (see `LICENSE`). It is a
derivative of [WhisperWriter](https://github.com/savbell/whisper-writer) by
Savannah Bell (GPL-3.0) and includes substantial modifications from the
previous private 0.6.x fork.

## Original project assets

- `assets/sounds/*.wav` — audio fragments of original melodies by **Skyslamp**
  (the project author): «Your Soul» (`transcribe.wav`, `finished.wav`),
  «Sand start» (`start.wav`), «Dark pause» (`pause.wav`), «Spr!te stop»
  (`stop.wav`, `cancel.wav`); `beep.wav` is a short service signal. They are not
  third-party samples. The original stereo fragments are kept in
  `assets/sounds/masters/`.
- Logo, icons, splash and wordmark — original artwork created for Skyslamp Whisper.

## Runtime components

| Component | License | Notes |
| --- | --- | --- |
| [transcribe.cpp](https://github.com/handy-computer/transcribe.cpp) (`transcribe-cpp` / `transcribe-cpp-native`) | MIT | GGUF speech-to-text runtime (ggml; CPU, Vulkan, CUDA, Metal) |
| [PySide6 / Qt 6](https://doc.qt.io/qt-6/lgpl.html) | LGPL-3.0 | UI, tray and hotkey-related widgets |
| [NumPy](https://numpy.org/) | BSD-3-Clause | Audio buffers and resampling |
| [sounddevice](https://python-sounddevice.readthedocs.io/) / PortAudio | MIT | Microphone capture |
| [python-soundfile](https://python-soundfile.readthedocs.io/) / libsndfile | BSD-3-Clause / LGPL-2.1 | Audio file decoding/encoding |
| [webrtcvad-wheels](https://pypi.org/project/webrtcvad-wheels/) | MIT | Voice activity detection |
| [httpx](https://www.python-httpx.org/) / [socksio](https://pypi.org/project/socksio/) | BSD-3-Clause / MIT | HTTP client and SOCKS proxy |
| [pynput](https://pypi.org/project/pynput/) / [pyperclip](https://pypi.org/project/pyperclip/) | LGPL-3.0 / BSD-3-Clause | Global input and clipboard |
| [PyYAML](https://pyyaml.org/) | MIT | Configuration |

## Local speech models (downloaded on demand, not part of this repository)

The app downloads GGUF conversions published by
[`handy-computer`](https://huggingface.co/handy-computer). Each model keeps the
license of its upstream project:

| Model | Upstream | License |
| --- | --- | --- |
| GigaAM v4 (`gigaam-v4-e2e-rnnt-Q8_0.gguf`) | [ai-sage/GigaAM-v4](https://huggingface.co/ai-sage/GigaAM-v4) | MIT |
| GigaAM v3 (`gigaam-v3-e2e-rnnt-Q8_0.gguf`) | [ai-sage/GigaAM-v3](https://huggingface.co/ai-sage/GigaAM-v3) | MIT |
| Parakeet v3 (`parakeet-tdt-0.6b-v3-Q8_0.gguf`) | [nvidia/parakeet-tdt-0.6b-v3](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3) | CC-BY-4.0 |
| Qwen3-ASR 0.6B (`Qwen3-ASR-0.6B-Q8_0.gguf`) | [Qwen/Qwen3-ASR-0.6B](https://huggingface.co/Qwen/Qwen3-ASR-0.6B) | Apache-2.0 |
| Whisper large-v3-turbo (`whisper-large-v3-turbo-Q8_0.gguf`) | [openai/whisper-large-v3-turbo](https://huggingface.co/openai/whisper-large-v3-turbo) | MIT |

If you redistribute a package with a bundled model (for example the
`-BundleDefaultModel` build), keep the corresponding model license and
attribution with it.
