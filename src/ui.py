"""System tray UI for PushScribe.

A pystray icon showing the PushScribe mic glyph (same look as
assets/pushscribe.ico) with a state-colored capsule (idle=brand red,
recording=brand red, processing=orange), drawn at runtime with Pillow —
no asset files. The menu
offers status, Enabled, Settings, History, Open log and Quit. Short acoustic
feedback beeps (via winsound, no WAV assets) mark recording start and
abort/error.
"""
from __future__ import annotations

import logging
import threading
import winsound
from pathlib import Path
from typing import Callable, Optional

import pystray
from PIL import Image, ImageDraw

from .config import load_config
from .i18n import t

logger = logging.getLogger(__name__)

_ICON_SIZE = 64

# Capsule color per state; the rest of the mic glyph stays constant. Idle uses
# the brand red of the app icon (assets/pushscribe.ico), recording the same
# red, processing the same orange as the overlay.
_STATE_COLORS: dict[str, tuple[int, int, int, int]] = {
    "loading": (85, 85, 85, 255),
    "disabled": (85, 85, 85, 255),
    "error": (232, 40, 11, 255),
    "stopped": (85, 85, 85, 255),
    "idle": (232, 40, 11, 255),
    "recording": (232, 40, 11, 255),
    "processing": (240, 150, 30, 255),
}

_ICON_BG = (13, 13, 13, 255)  # dark rounded square, as in assets/pushscribe.ico
_ICON_ACCENT = (240, 237, 232, 255)  # paper-white bracket/stem/foot

# (frequency_hz, duration_ms)
_BEEP_START = (1200, 90)
_BEEP_ERROR = (300, 150)


def _draw_icon(color: tuple[int, int, int, int]) -> Image.Image:
    """Draws the PushScribe mic glyph (same geometry as scripts/make_icon.py,
    scaled) with the capsule in the given state color. Rendered at 4x and
    downscaled so the arc stays crisp at tray size.
    """
    base = 256
    image = Image.new("RGBA", (base, base), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle([8, 8, 248, 248], radius=52, fill=_ICON_BG)
    draw.rounded_rectangle([98, 52, 158, 150], radius=30, fill=color)
    draw.arc([76, 96, 180, 186], start=0, end=180, fill=_ICON_ACCENT, width=14)
    draw.rectangle([121, 182, 135, 208], fill=_ICON_ACCENT)
    draw.rectangle([94, 204, 162, 218], fill=_ICON_ACCENT)
    return image.resize((_ICON_SIZE, _ICON_SIZE), Image.LANCZOS)


def _safe_beep(frequency: int, duration_ms: int) -> None:
    if not load_config().get("ui", {}).get("sounds", True):
        return

    def _play() -> None:
        try:
            winsound.Beep(frequency, duration_ms)
        except Exception:
            logger.debug("winsound.Beep failed", exc_info=True)

    threading.Thread(target=_play, daemon=True).start()


class TrayUI:
    def __init__(
        self,
        on_toggle_enabled: Callable[[bool], None],
        on_open_history: Callable[[], None],
        on_open_settings: Callable[[], None],
        on_open_log: Callable[[], None],
        on_quit: Callable[[], None],
        log_path: Path,
    ):
        self._on_toggle_enabled = on_toggle_enabled
        self._on_open_history = on_open_history
        self._on_open_settings = on_open_settings
        self._on_open_log = on_open_log
        self._on_quit = on_quit
        self._log_path = log_path

        self._enabled = True
        self._state = "loading"
        self._lang = "en"
        self._hotkey = "f9"
        self._mode = "hold"
        self._icons = {state: _draw_icon(color) for state, color in _STATE_COLORS.items()}
        self._icon: Optional[pystray.Icon] = None

    def _status_line(self) -> str:
        status = t(self._state, self._lang)
        if self._state in ("idle", "recording", "processing", "disabled"):
            key = self._hotkey.replace("_", " ").title()
            status += f" · {key} ({t(self._mode, self._lang)})"
        return status

    def configure(self, config: dict, enabled: bool) -> None:
        self._lang = config["uiLanguage"]
        self._hotkey = config["hotkey"]
        self._mode = config["hotkeyMode"]
        self._enabled = enabled

    def _build_menu(self) -> pystray.Menu:
        return pystray.Menu(
            pystray.MenuItem(lambda item: self._status_line(), None, enabled=False),
            pystray.MenuItem(lambda item: t("enabled", self._lang), self._handle_toggle,
                             checked=lambda item: self._enabled),
            pystray.MenuItem(lambda item: t("settings", self._lang), self._handle_open_settings),
            pystray.MenuItem(lambda item: t("history", self._lang), self._handle_history),
            pystray.MenuItem(lambda item: t("open_log", self._lang), self._handle_open_log),
            pystray.MenuItem(lambda item: t("quit", self._lang), self._handle_quit),
        )

    def _handle_toggle(self, icon, item) -> None:
        self._enabled = not self._enabled
        try:
            self._on_toggle_enabled(self._enabled)
        except Exception:
            logger.exception("on_toggle_enabled handler failed")

    def _handle_history(self, icon, item) -> None:
        try:
            self._on_open_history()
        except Exception:
            logger.exception("on_open_history handler failed")

    def _handle_open_settings(self, icon, item) -> None:
        try:
            self._on_open_settings()
        except Exception:
            logger.exception("on_open_settings handler failed")

    def _handle_open_log(self, icon, item) -> None:
        try:
            self._on_open_log()
        except Exception:
            logger.exception("on_open_log handler failed")

    def _handle_quit(self, icon, item) -> None:
        try:
            self._on_quit()
        finally:
            if self._icon is not None:
                self._icon.stop()

    def run(self) -> None:
        """Blocks until Quit is chosen. Intended to be called from the main
        thread (pystray's Windows backend requires this).
        """
        self._icon = pystray.Icon("PushScribe", self._icons[self._state], self._status_line(), self._build_menu())
        self._icon.run()

    def set_state(self, state: str) -> None:
        self._state = state
        if self._icon is None or state not in self._icons:
            return
        self._icon.icon = self._icons[state]
        self._icon.title = self._status_line()
        self._icon.update_menu()

    def stop(self) -> None:
        if self._icon is not None:
            self._icon.stop()

    @staticmethod
    def beep_start() -> None:
        _safe_beep(*_BEEP_START)

    @staticmethod
    def beep_error() -> None:
        _safe_beep(*_BEEP_ERROR)
