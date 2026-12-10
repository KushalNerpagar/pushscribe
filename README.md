# PushScribe

Local, free push-to-talk dictation for Windows: hold a key, speak, and text appears in any app; Whisper runs locally on your GPU, with CPU fallback.

<!-- demo gif: docs/demo.gif -->

## Features

- Instant hotkey registration while models load in the background.
- Live typing via LocalAgreement-2: words are committed after two matching previews.
- Hold and toggle modes, with keyboard or mouse-button triggers.
- Pre-roll audio buffer so first words are not cut off.
- Offline dictation after the first model download.
- Optional rule-based cleanup or Claude Haiku cleanup.
- Local dictation history, Windows autostart, and English/German/Spanish UI.

## Requirements

- Windows 10/11 and Python 3.10+.
- NVIDIA GPU with CUDA recommended; CPU fallback works but is slower.
- A microphone and the Microsoft Edge WebView2 runtime (preinstalled on Windows 11).

## Install

Clone the repository:

```bat
git clone https://github.com/nyvzn00-dev/pushscribe.git
cd pushscribe
scripts\setup.cmd
run-pushscribe.cmd
```

On first start a short setup wizard walks you through microphone and trigger key; settings are stored in `config.json` (see `config.example.json` for all keys). Setup installs dependencies into `.venv`. The first start downloads approximately 1.6 GB of models and needs internet access.

## Usage

1. Start `run-pushscribe.cmd` and select your microphone and trigger in Settings.
2. Focus a text field in any app, hold F9, speak, then release to finish.
3. In toggle mode, press once to start and again to finish. Mouse triggers are available in Settings.

The tray menu provides Settings, history, enable/disable, logs, and quit. Live typing starts once the preview model is ready; final transcription can replace the preview. Keep focus in the intended text field while dictating.

## Configuration

Settings are saved in `config.json`. See [config.example.json](config.example.json) for a complete example without secrets. Missing keys use code defaults. Restart after changing the model, compute device, overlay, or live-preview settings.

| Key | Example value | Meaning |
| --- | --- | --- |
| `hotkey` | `"f9"` | Keyboard key or `mouse:x1`, `mouse:x2`, `mouse:middle`. |
| `hotkeyMode` | `"hold"` | `hold` or `toggle`. |
| `autostart` | `false` | Start at Windows sign-in for the current user. |
| `uiLanguage` | `"en"` | UI language: `en` or `de`. |
| `setupComplete` | `false` | Whether first-run setup is complete. |
| `model` | `"large-v3-turbo"` | Final Whisper model. |
| `device` | `"auto"` | Compute device: `auto`, `cuda`, or `cpu`. |
| `language` | `"auto"` | Auto-detection or a Whisper language code. |
| `history.enabled` | `true` | Store successful dictations locally. |
| `history.maxEntries` | `50` | Maximum retained history entries. |
| `cleanup.enabled` | `true` | Enable transcript cleanup. |
| `cleanup.backend` | `"rules"` | Local `rules` or remote `haiku`; code default is `haiku`. |
| `cleanup.envFile` | `null` | Optional API-key file; relative paths resolve from the project. |
| `cleanup.model` | `"claude-haiku-4-5-20251001"` | Anthropic model for Haiku cleanup. |
| `cleanup.timeoutSeconds` | `6` | Cleanup request timeout. |
| `audio.sampleRate` | `16000` | Microphone sample rate in Hz. |
| `audio.minMs` | `300` | Minimum recording duration in milliseconds. |
| `audio.maxSeconds` | `120` | Maximum recording duration. |
| `audio.device` | `null` | Default microphone, device index, or device-name substring. |
| `audio.preRollMs` | `500` | Buffered audio included before the trigger. |
| `paste.restoreClipboardAfterMs` | `400` | Delay before restoring the clipboard after pasting. |
| `ui.overlay` | `true` | Show recording overlay. |
| `ui.sounds` | `true` | Play short start and error beeps. |
| `livePreview.enabled` | `true` | Enable live transcription previews. |
| `livePreview.model` | `"small"` | Preview Whisper model. |
| `livePreview.intervalMs` | `800` | Interval between preview passes. |
| `livePreview.mode` | `"type"` | Type into the focused app, or use `overlay`. |
| `livePreview.replaceOnFinal` | `true` | Replace live-typed text with the final transcript. |

## Optional Claude cleanup

Set `cleanup.enabled` to `true` and `cleanup.backend` to `"haiku"` to use Claude. API access requires your own Anthropic key and may incur charges.

`ANTHROPIC_API_KEY` lookup order is: environment variable > `cleanup.envFile` > project `.env`. An env file contains `ANTHROPIC_API_KEY=your-key`. Do not commit keys.

Text is sent to Anthropic only when the backend is `haiku` and cleanup is enabled with a usable key. Missing keys or failed requests return the raw transcript. Use `rules` or disable cleanup to keep processing offline.

## Privacy

Audio never leaves the machine. Whisper processes audio locally; optional Haiku cleanup sends transcript text to Anthropic. `history.json` is local and can be disabled or cleared in Settings. Model downloads require internet access on first use.

## Troubleshooting

- Check `pushscribe.log` for application errors and `settings.log` for Settings errors.
- Empty transcription: pick the correct microphone in Settings and check its input level.
- CUDA DLL issues: the app falls back to CPU; set `device` to `"cpu"` and restart if needed.
- Settings window cannot open: verify that WebView2 is installed.

## Selftest

```bat
.venv\Scripts\python.exe scripts\selftest.py
```

The selftest uses Windows SAPI-generated speech and may download models if they are not cached. It also checks configuration, cleanup, UI translations, history, hotkeys, and mocked autostart. It temporarily exercises the clipboard. For a syntax-only check without model downloads:

```bat
.venv\Scripts\python.exe -m compileall -q src scripts pushscribe.pyw
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE). Bundled fonts are licensed under the SIL Open Font License; see the license files in [src/webui/fonts](src/webui/fonts).
