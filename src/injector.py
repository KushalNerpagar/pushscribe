"""Injects transcribed text into whatever field currently has focus.

Windows has no reliable universal "type into the focused control" API that
works consistently across native apps, browsers, and Electron apps, so the
standard approach (and the one used here) is: clipboard + a synthetic
Ctrl+V. The previous clipboard contents are backed up first and restored
afterwards on a short delay; non-text clipboard contents (images, files,
etc.) are simply not restorable and are left alone rather than causing an
error.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Optional

import win32clipboard
import win32con
from pynput.keyboard import Controller, Key

logger = logging.getLogger(__name__)

_CLIPBOARD_RETRY_ATTEMPTS = 5
_CLIPBOARD_RETRY_DELAY_SECONDS = 0.05

_keyboard_controller = Controller()


def _with_clipboard_retry(func):
    """Runs ``func`` with the clipboard open, retrying OpenClipboard on the
    transient "clipboard is locked by another process" failure Windows can
    return.
    """
    last_exc: Optional[Exception] = None
    for _ in range(_CLIPBOARD_RETRY_ATTEMPTS):
        try:
            win32clipboard.OpenClipboard()
        except Exception as exc:  # pywintypes.error when another process holds it
            last_exc = exc
            time.sleep(_CLIPBOARD_RETRY_DELAY_SECONDS)
            continue
        try:
            return func()
        finally:
            win32clipboard.CloseClipboard()
    raise RuntimeError(
        f"Could not access clipboard after {_CLIPBOARD_RETRY_ATTEMPTS} attempts"
    ) from last_exc


def read_clipboard_text() -> Optional[str]:
    """Returns the current clipboard text, or ``None`` if it holds no text
    (e.g. an image) or could not be read.
    """
    def _read() -> Optional[str]:
        if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
            return win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
        return None

    try:
        return _with_clipboard_retry(_read)
    except Exception as exc:
        logger.warning("Could not read clipboard for backup: %s", exc)
        return None


def write_clipboard_text(text: str) -> None:
    """Overwrites the clipboard with ``text``. Raises on failure so callers
    can decide whether to abort the injection.
    """
    def _write() -> None:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, text)

    _with_clipboard_retry(_write)


def _send_paste_shortcut() -> None:
    _keyboard_controller.press(Key.ctrl)
    _keyboard_controller.press("v")
    _keyboard_controller.release("v")
    _keyboard_controller.release(Key.ctrl)


class Injector:
    def __init__(self, restore_clipboard_after_ms: int = 400):
        self._restore_after_ms = restore_clipboard_after_ms

    def inject(self, text: str) -> bool:
        """Pastes ``text`` into the currently focused field. Returns
        immediately; the previous clipboard content is restored on a
        background timer. Returns whether clipboard write and Ctrl+V succeeded.
        """
        if not text:
            return False

        previous_text = read_clipboard_text()

        try:
            write_clipboard_text(text)
        except Exception:
            logger.exception("Failed to write text to clipboard; aborting injection")
            return False

        success = True
        try:
            _send_paste_shortcut()
        except Exception:
            logger.exception("Failed to send Ctrl+V")
            success = False

        timer = threading.Timer(
            self._restore_after_ms / 1000,
            self._restore_clipboard,
            args=(previous_text,),
        )
        timer.daemon = True
        timer.start()
        return success

    @staticmethod
    def _restore_clipboard(previous_text: Optional[str]) -> None:
        if previous_text is None:
            return
        try:
            write_clipboard_text(previous_text)
        except Exception:
            logger.exception("Failed to restore previous clipboard content")
