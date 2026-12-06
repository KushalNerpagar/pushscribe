"""Global push-to-talk hotkey listener.

Supports two hotkey forms (see ``config.parse_hotkey``): a keyboard key
(e.g. ``"f9"``, ``"caps_lock"``) or a mouse button (``"mouse:x1"``,
``"mouse:x2"``, ``"mouse:middle"``).

Debouncing: a press is only considered the start of a dictation if the key
is still held after ``MIN_HOLD_SECONDS`` — this avoids false triggers from
accidental taps.

Suppression: on Windows, pynput can prevent a keyboard event from reaching
any other application via a low-level keyboard hook (``win32_event_filter``
+ ``suppress_event()``). Crucially, calling ``suppress_event()`` raises
internally and short-circuits pynput's normal ``on_press``/``on_release``
dispatch for that event (verified empirically), so for the keyboard case all
press/release/debounce handling happens *inside* the filter callback itself,
which must stay fast and always hand off real work to a background thread —
it runs on the raw OS hook thread, and a slow hook can be silently disabled
by Windows. Mouse X-buttons cannot be suppressed this way in pynput, so
mouse hotkeys are only observed, never swallowed, per the brief.
"""
from __future__ import annotations

import logging
import queue
import threading
from typing import Callable, Optional

from pynput import keyboard, mouse

from .config import parse_hotkey

logger = logging.getLogger(__name__)

MIN_HOLD_SECONDS = 0.15

# Standard Win32 WM_* message identifiers for WH_KEYBOARD_LL hook payloads.
_WM_KEYDOWN = 0x0100
_WM_KEYUP = 0x0101
_WM_SYSKEYDOWN = 0x0104
_WM_SYSKEYUP = 0x0105
_PRESS_MESSAGES = (_WM_KEYDOWN, _WM_SYSKEYDOWN)
_RELEASE_MESSAGES = (_WM_KEYUP, _WM_SYSKEYUP)

_MOUSE_BUTTON_MAP = {
    "x1": mouse.Button.x1,
    "x2": mouse.Button.x2,
    "middle": mouse.Button.middle,
}


def _resolve_keyboard_vk(name: str) -> int:
    """Resolves a hotkey name to its Windows virtual-key code. Accepts
    pynput key names (``"f9"``, ``"caps_lock"``, ``"a"``) and the raw
    ``"vkNNN"`` form that the settings window writes for keys without a
    pynput name (e.g. numpad keys).
    """
    if name.startswith("vk") and name[2:].isdigit():
        return int(name[2:])

    key_enum_member = getattr(keyboard.Key, name, None)
    if key_enum_member is not None:
        vk = key_enum_member.value.vk
        if vk is not None:
            return vk

    if len(name) == 1:
        try:
            import win32api

            result = win32api.VkKeyScanW(ord(name))
            if result != -1:
                return result & 0xFF
        except Exception as exc:  # pragma: no cover - defensive
            raise ValueError(f"Could not resolve virtual-key code for {name!r}: {exc}") from exc

    raise ValueError(f"Unknown or unresolvable keyboard hotkey name: {name!r}")


class HotkeyListener:
    """Watches for a configured hotkey being held down and fires
    ``on_start`` after :data:`MIN_HOLD_SECONDS`, then ``on_stop`` on release.

    Both callbacks run in order on a background worker, never on a pynput
    listener/hook thread. Toggle mode acts immediately on each fresh press.
    """

    def __init__(self, hotkey: str, on_start: Callable[[], None], on_stop: Callable[[], None], mode: str = "hold"):
        if mode not in ("hold", "toggle"):
            raise ValueError(f"Invalid hotkey mode: {mode}")
        self._mode = mode
        self._kind, self._value = parse_hotkey(hotkey)
        self._on_start = on_start
        self._on_stop = on_stop
        self._callbacks = queue.SimpleQueue()

        self._target_vk: Optional[int] = None
        self._target_button = None
        if self._kind == "keyboard":
            self._target_vk = _resolve_keyboard_vk(self._value)
        else:
            self._target_button = _MOUSE_BUTTON_MAP[self._value]

        self._lock = threading.Lock()
        self._pending_timer: Optional[threading.Timer] = None
        self._is_down = False
        self._is_active = False  # True once on_start has actually fired for the current hold

        self._keyboard_listener: Optional[keyboard.Listener] = None
        self._mouse_listener: Optional[mouse.Listener] = None

    # -- lifecycle ------------------------------------------------------

    def start(self) -> None:
        threading.Thread(target=self._run_callbacks, daemon=True).start()
        if self._kind == "keyboard":
            listener = keyboard.Listener(win32_event_filter=self._win32_event_filter)
            self._keyboard_listener = listener
            listener.start()
        else:
            listener = mouse.Listener(on_click=self._on_click)
            self._mouse_listener = listener
            listener.start()
        logger.info("Hotkey listener started for %s:%s", self._kind, self._value)

    def stop(self) -> None:
        if self._keyboard_listener is not None:
            self._keyboard_listener.stop()
            self._keyboard_listener = None
        if self._mouse_listener is not None:
            self._mouse_listener.stop()
            self._mouse_listener = None
        with self._lock:
            self._is_down = False
            self._is_active = False
            self._cancel_pending_timer_locked()
            self._callbacks.put(None)
        logger.info("Hotkey listener stopped")

    # -- keyboard path: all logic lives in the low-level hook filter -------

    def _win32_event_filter(self, msg: int, data) -> None:
        # Non-matching keys must pass through untouched — suppressing here
        # would swallow the entire keyboard system-wide.
        if data.vkCode != self._target_vk:
            return
        try:
            if msg in _PRESS_MESSAGES:
                self._handle_press()
            elif msg in _RELEASE_MESSAGES:
                self._handle_release()
        finally:
            # Suppress only the configured key from reaching other apps,
            # for both press and release. This call raises internally by
            # design (pynput's suppression mechanism) — it must be the last
            # thing we do.
            listener = self._keyboard_listener
            if listener is not None:
                listener.suppress_event()

    # -- mouse path: pynput's normal on_click callback, no suppression -----

    def _on_click(self, x: int, y: int, button, pressed: bool) -> None:
        if button != self._target_button:
            return
        if pressed:
            self._handle_press()
        else:
            self._handle_release()

    # -- shared debounce state machine --------------------------------------

    def _handle_press(self) -> None:
        with self._lock:
            if self._is_down:
                return  # OS auto-repeat or duplicate event; ignore
            self._is_down = True
            if self._mode == "toggle":
                self._is_active = not self._is_active
                self._dispatch(self._on_start if self._is_active else self._on_stop)
                return
            timer = threading.Timer(MIN_HOLD_SECONDS, self._fire_start)
            timer.daemon = True
            self._pending_timer = timer
            timer.start()

    def _fire_start(self) -> None:
        with self._lock:
            if not self._is_down:
                return  # released before the debounce threshold elapsed
            self._is_active = True
            self._pending_timer = None
            self._dispatch(self._on_start)

    def _handle_release(self) -> None:
        with self._lock:
            self._is_down = False
            if self._mode == "toggle":
                return
            was_active = self._is_active
            self._is_active = False
            self._cancel_pending_timer_locked()
            if was_active:
                self._dispatch(self._on_stop)
        # else: released before the debounce threshold — nothing was started.

    def _cancel_pending_timer(self) -> None:
        with self._lock:
            self._cancel_pending_timer_locked()

    def _cancel_pending_timer_locked(self) -> None:
        if self._pending_timer is not None:
            self._pending_timer.cancel()
            self._pending_timer = None

    def _dispatch(self, callback: Callable[[], None]) -> None:
        self._callbacks.put(callback)

    def _run_callbacks(self) -> None:
        # Preserve press/release order without doing any work on the OS hook.
        while True:
            callback = self._callbacks.get()
            if callback is None:
                return
            try:
                callback()
            except Exception:
                logger.exception("Hotkey callback raised an unhandled exception")
