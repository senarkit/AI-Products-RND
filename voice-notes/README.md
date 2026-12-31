# Voice Notes — On-device Speech to Text

A standalone browser app that transcribes speech **entirely on-device**: live microphone dictation with streaming words, or drop in an audio/video file and get a timestamped transcript you can click to seek.

## How it works
- Engine: Telegram's open-source **TinyASR** (Apache-2.0) — INT4 Zipformer models, ~34 MB per language pack, run via WebAssembly in a Web Worker.
- Language packs (English, Hindi/Marathi/Urdu, Bengali, Tamil/Telugu/Kannada/Malayalam, Spanish/Italian/Portuguese, French/German, Arabic, Japanese, Korean, Chinese, and more) download once from [TelegramMessenger/TinyASR on Hugging Face](https://huggingface.co/TelegramMessenger/TinyASR) and are cached by the browser.
- Silero VAD (bundled with TinyASR) detects speech so silence is skipped.
- No server, no API key, no audio leaves the device.

## Features
- Live streaming transcription with interim (grey) words that firm up as you speak
- File transcription with progress and click-a-word-to-seek playback
- Live waveform, word count, copy-to-clipboard
- Light, responsive UI for desktop and mobile

## Notes
- The TinyASR WebAssembly engine (Apache-2.0) is loaded from the upstream project's GitHub Pages at runtime; the interface and worker glue in `index.html` are original to this project.
- Model packs are fetched from Hugging Face at runtime, so first use of a language needs internet; afterwards the browser cache serves them.
