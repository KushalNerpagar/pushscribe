"""Local dictation history; storage failures never interrupt dictation."""
import json
import logging
from datetime import datetime, timezone

from .config import PROJECT_ROOT, load_config
from .storage import write_json_atomic

logger = logging.getLogger(__name__)
HISTORY_PATH = PROJECT_ROOT / "history.json"


def load_history() -> list:
    try:
        if not HISTORY_PATH.exists():
            return []
        entries = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
        if not isinstance(entries, list):
            raise ValueError("History must contain a JSON array")
        return entries
    except Exception:
        logger.exception("Failed to load dictation history")
        return []


def append_entry(text: str, duration_ms: int, config: dict | None = None) -> None:
    try:
        settings = (config if config is not None else load_config())["history"]
        if not settings["enabled"] or not text.strip():
            return
        entry = {"ts": datetime.now(timezone.utc).isoformat(), "text": text,
                 "durationMs": int(duration_ms)}
        entries = [entry, *load_history()][:max(0, int(settings["maxEntries"]))]
        write_json_atomic(HISTORY_PATH, entries)
    except Exception:
        logger.exception("Failed to append dictation history")


def clear_history() -> None:
    try:
        write_json_atomic(HISTORY_PATH, [])
    except Exception:
        logger.exception("Failed to clear dictation history")
        raise
