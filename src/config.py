"""Configuration loading for PushScribe.

Reads ``config.json`` (a sibling of the ``src/`` package, i.e. the project
root) and merges it over sane defaults. A missing file, a malformed file, or
a partially filled-in file are all fine — anything not present falls back to
the default value for that field.
"""
from __future__ import annotations

import copy
import json
import logging
from pathlib import Path
from typing import Any

from .storage import write_json_atomic

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_ROOT / "config.json"

DEFAULT_CONFIG: dict[str, Any] = {
    "hotkeyMode": "hold",
    "autostart": False,
    "uiLanguage": "en",
    "history": {"enabled": True, "maxEntries": 50},
    "setupComplete": False,
    "hotkey": "f9",
    "model": "large-v3-turbo",
    "device": "auto",
    "language": "auto",
    "cleanup": {
        "enabled": True,
        "backend": "haiku",
        "envFile": None,
        "model": "claude-haiku-4-5-20251001",
        "timeoutSeconds": 6,
    },
    "audio": {
        "sampleRate": 16000,
        "minMs": 300,
        "maxSeconds": 120,
        "device": None,
        "preRollMs": 500,
    },
    "paste": {
        "restoreClipboardAfterMs": 400,
    },
    "ui": {
        "overlay": True,
        "sounds": True,
    },
    "livePreview": {
        "enabled": True,
        "model": "small",
        "intervalMs": 800,
        "mode": "type",
        "replaceOnFinal": True,
    },
}

_VALID_MOUSE_BUTTONS = {"x1", "x2", "middle"}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merges ``override`` onto a copy of ``base``.

    Never mutates either input; returns a new dict.
    """
    merged = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def parse_hotkey(hotkey: str) -> tuple[str, str]:
    """Splits a hotkey string into ``(kind, value)``.

    ``kind`` is ``"mouse"`` for the ``"mouse:x1"`` / ``"mouse:x2"`` /
    ``"mouse:middle"`` forms, otherwise ``"keyboard"`` and ``value`` is the
    lowercased pynput key name (e.g. ``"f9"``, ``"caps_lock"``).
    """
    if not isinstance(hotkey, str) or not hotkey.strip():
        raise ValueError("hotkey must be a non-empty string")

    hotkey = hotkey.strip()
    if hotkey.lower().startswith("mouse:"):
        button = hotkey.split(":", 1)[1].strip().lower()
        if button not in _VALID_MOUSE_BUTTONS:
            raise ValueError(
                f"Unsupported mouse hotkey button {button!r}; expected one of "
                f"{sorted(_VALID_MOUSE_BUTTONS)}"
            )
        return "mouse", button

    return "keyboard", hotkey.lower()


def load_config(path: Path | None = None) -> dict[str, Any]:
    """Loads ``config.json`` and merges it over :data:`DEFAULT_CONFIG`.

    Never raises for a missing or unreadable file — falls back to defaults
    and logs a warning instead. Does raise :class:`ValueError` if the
    resulting ``hotkey`` value is malformed, since that is a configuration
    mistake the user needs to know about immediately at startup.
    """
    config_path = path or CONFIG_PATH
    user_config: dict[str, Any] = {}

    if config_path.exists():
        try:
            with config_path.open("r", encoding="utf-8") as fh:
                loaded = json.load(fh)
            if isinstance(loaded, dict):
                user_config = loaded
            else:
                logger.warning(
                    "%s did not contain a JSON object; ignoring, using defaults", config_path
                )
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Failed to read %s (%s); falling back to defaults", config_path, exc)
    else:
        logger.info("No config.json found at %s; using defaults", config_path)

    merged = _deep_merge(DEFAULT_CONFIG, user_config)
    if config_path.exists() and "setupComplete" not in user_config:
        merged["setupComplete"] = True
    for key, allowed in (("hotkeyMode", ("hold", "toggle")), ("uiLanguage", ("en", "de", "es", "fr"))):
        if merged[key] not in allowed:
            logger.warning("Invalid %s=%r; using default", key, merged[key])
            merged[key] = DEFAULT_CONFIG[key]

    # Validate the hotkey now so a typo surfaces at startup, not mid-session.
    parse_hotkey(merged["hotkey"])

    return merged


def save_config_partial(patch: dict) -> None:
    """Merge only supplied fields, preserving existing user values.

    Refuse to overwrite an unreadable file so a save cannot erase settings.
    """
    try:
        current = {}
        if CONFIG_PATH.exists():
            current = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if not isinstance(current, dict):
                raise ValueError("Config must contain a JSON object")
            current.setdefault("setupComplete", True)
        else:
            current["setupComplete"] = False
        write_json_atomic(CONFIG_PATH, _deep_merge(current, patch))
    except Exception:
        logger.exception("Failed to save config.json")
        raise
