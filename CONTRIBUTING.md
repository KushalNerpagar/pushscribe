# Contributing

## Setup

Use Windows 10/11 and Python 3.10+. Clone the repository, run `scripts\setup.cmd`, and copy `config.example.json` to `config.json` for a new installation. Start with `run-pushscribe.cmd`. See the README for GPU and WebView2 requirements.

## Changes and checks

Keep changes small and focused. Explain the problem, resulting behavior, and validation in your PR. Run `.venv\Scripts\python.exe scripts\selftest.py` before submitting PRs; the speech checks may download models on first use. Report any checks you could not run. Never commit API keys, personal config, history, or logs.

Use type hints, follow the surrounding code style, and log errors rather than silently swallowing them. Expected absence, such as a missing registry value during cleanup, may be handled explicitly.

## Adding a UI language

Add translations for every key in `src/i18n.py`, including settings strings. Extend the language validation in `src/config.py` and the language selector in the web UI. Update the i18n parity test in `scripts/selftest.py` to compare the new language's keys with English, and run it with the selftest. Check the tray, setup flow, Settings, and history for missing translations and text overflow.
