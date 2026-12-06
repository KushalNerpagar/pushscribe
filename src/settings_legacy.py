"""PushScribe settings window.

A small standalone Tkinter UI for picking the microphone (sounddevice input
device) and the push-to-talk trigger key, with a live input-level meter so
the user can immediately see whether the selected microphone is actually
delivering audio (the root cause behind the original
"Recording discarded (too short or empty)" bug: the Windows default input
device silently produced no frames).

Runs as its own OS process (``python -m src.settings``), started as a
detached subprocess from the tray menu — it must NOT run inside the main
PushScribe process, since Tkinter's mainloop and pystray's Windows mainloop
cannot share a thread.

Nothing in this module may crash on import or at rest: :func:`list_input_devices`
is also called directly (no window) by the selftest.
"""
from __future__ import annotations

import logging
import threading
import tkinter as tk
from tkinter import ttk
from typing import Any, Optional

import numpy as np
import sounddevice as sd
from pynput import keyboard

from . import config as config_module

logger = logging.getLogger(__name__)

_METER_UPDATE_MS = 66  # ~15 Hz
_METER_BLOCKSIZE = 512
_METER_SAMPLE_RATE = 16000
# float32 RMS for normal speech sits well under 1.0; scale generously so the
# bar visibly moves for a typical speaking volume instead of staying near 0.
_METER_SCALE = 400.0


def list_input_devices() -> list[dict[str, Any]]:
    """Returns all input-capable sounddevice devices as
    ``[{"index": int, "name": str, "is_default": bool}, ...]``.

    Never raises: on any failure (e.g. no audio subsystem available) it logs
    and returns an empty list, so callers (including the selftest, which has
    no guaranteed audio hardware) can always call this safely.
    """
    try:
        devices = sd.query_devices()
    except Exception:
        logger.exception("Failed to query audio devices")
        return []

    try:
        default_input = sd.default.device[0]
    except Exception:
        default_input = None

    result: list[dict[str, Any]] = []
    for idx, dev in enumerate(devices):
        try:
            if dev.get("max_input_channels", 0) > 0:
                result.append(
                    {
                        "index": idx,
                        "name": dev.get("name", f"Device {idx}"),
                        "is_default": idx == default_input,
                    }
                )
        except Exception:
            continue
    return result


def _device_label(device: dict[str, Any]) -> str:
    suffix = " (Standard)" if device["is_default"] else ""
    return f"[{device['index']}] {device['name']}{suffix}"


def _resolve_current_selection(devices: list[dict[str, Any]], configured_device: Any) -> int:
    """Finds the combobox index matching the configured ``audio.device``
    value (int index, name substring, or None), falling back to the default
    device, then to the first entry, then to -1 if there are no devices.
    """
    if isinstance(configured_device, bool):
        configured_device = None  # guard against JSON true/false landing here
    if isinstance(configured_device, int):
        for i, d in enumerate(devices):
            if d["index"] == configured_device:
                return i
    elif isinstance(configured_device, str) and configured_device.strip():
        lowered = configured_device.lower()
        for i, d in enumerate(devices):
            if lowered in d["name"].lower():
                return i

    for i, d in enumerate(devices):
        if d["is_default"]:
            return i
    return 0 if devices else -1


class SettingsWindow:
    def __init__(self, root: tk.Tk):
        self._root = root
        self._config = config_module.load_config()
        self._devices = list_input_devices()

        self._meter_stream: Optional[sd.InputStream] = None
        self._meter_lock = threading.Lock()
        self._meter_level = 0.0

        self._key_listener: Optional[keyboard.Listener] = None
        self._capturing_hotkey = False
        self._pending_hotkey: Optional[str] = None

        root.title("PushScribe — Einstellungen")
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self._on_close)

        self._build_widgets()
        self._open_meter_stream_for_selection()
        self._schedule_meter_update()

    # -- widget construction --------------------------------------------

    def _build_widgets(self) -> None:
        pad = {"padx": 10, "pady": 6}

        mic_frame = ttk.LabelFrame(self._root, text="Mikrofon")
        mic_frame.grid(row=0, column=0, sticky="ew", **pad)

        labels = [_device_label(d) for d in self._devices] or ["Keine Eingabegeräte gefunden"]
        self._device_var = tk.StringVar()
        self._device_combo = ttk.Combobox(
            mic_frame, textvariable=self._device_var, values=labels, state="readonly", width=50
        )
        self._device_combo.grid(row=0, column=0, padx=6, pady=6, sticky="ew")
        selection = _resolve_current_selection(self._devices, self._config["audio"].get("device"))
        if selection >= 0:
            self._device_combo.current(selection)
        self._device_combo.bind("<<ComboboxSelected>>", self._on_device_changed)

        self._meter = ttk.Progressbar(mic_frame, orient="horizontal", length=320, mode="determinate", maximum=100)
        self._meter.grid(row=1, column=0, padx=6, pady=(0, 4), sticky="ew")

        self._meter_error_var = tk.StringVar(value="")
        ttk.Label(mic_frame, textvariable=self._meter_error_var, foreground="red", wraplength=320).grid(
            row=2, column=0, padx=6, pady=(0, 6), sticky="w"
        )

        hotkey_frame = ttk.LabelFrame(self._root, text="Trigger-Taste")
        hotkey_frame.grid(row=1, column=0, sticky="ew", **pad)

        self._hotkey_var = tk.StringVar(value=str(self._config.get("hotkey", "f9")))
        ttk.Label(hotkey_frame, textvariable=self._hotkey_var, font=("Segoe UI", 11, "bold")).grid(
            row=0, column=0, padx=6, pady=6, sticky="w"
        )
        self._capture_button = ttk.Button(hotkey_frame, text="Taste setzen…", command=self._start_hotkey_capture)
        self._capture_button.grid(row=0, column=1, padx=6, pady=6)

        cleanup_frame = ttk.LabelFrame(self._root, text="Text-Aufräumen")
        cleanup_frame.grid(row=2, column=0, sticky="ew", **pad)

        current_backend = self._config["cleanup"].get("backend", "haiku")
        self._cleanup_backend_var = tk.StringVar(value=str(current_backend))
        ttk.Radiobutton(
            cleanup_frame,
            text="Regex (lokal, kostenlos, sofort)",
            variable=self._cleanup_backend_var,
            value="rules",
        ).grid(row=0, column=0, padx=6, pady=(6, 0), sticky="w")
        ttk.Radiobutton(
            cleanup_frame,
            text="Claude Haiku (API, gründlicher, ~0,1 ct/Diktat)",
            variable=self._cleanup_backend_var,
            value="haiku",
        ).grid(row=1, column=0, padx=6, pady=(0, 2), sticky="w")
        ttk.Label(
            cleanup_frame,
            text=(
                "Backend-Wechsel übernimmt die laufende App automatisch (cleanup ist "
                "hot-reload-fähig — im Gegensatz zu hotkey/model)."
            ),
            foreground="#555555",
            wraplength=340,
            justify="left",
        ).grid(row=2, column=0, padx=6, pady=(2, 6), sticky="w")

        self._status_var = tk.StringVar(value="")
        ttk.Label(self._root, textvariable=self._status_var, foreground="#1a7a1a", wraplength=340).grid(
            row=3, column=0, sticky="w", **pad
        )

        button_frame = ttk.Frame(self._root)
        button_frame.grid(row=4, column=0, sticky="e", **pad)
        ttk.Button(button_frame, text="Speichern", command=self._on_save).pack(side="right")

    # -- microphone level meter ------------------------------------------

    def _selected_device_index(self) -> Optional[int]:
        idx = self._device_combo.current()
        if idx < 0 or idx >= len(self._devices):
            return None
        return self._devices[idx]["index"]

    def _open_meter_stream_for_selection(self) -> None:
        self._close_meter_stream()
        device = self._selected_device_index()
        if device is None:
            self._meter_error_var.set("Kein Mikrofon ausgewählt.")
            return
        try:
            stream = sd.InputStream(
                device=device,
                channels=1,
                samplerate=_METER_SAMPLE_RATE,
                blocksize=_METER_BLOCKSIZE,
                dtype="float32",
                callback=self._meter_callback,
            )
            stream.start()
            self._meter_stream = stream
            self._meter_error_var.set("")
        except Exception as exc:
            logger.exception("Failed to open meter stream for device %s", device)
            self._meter_stream = None
            self._meter_error_var.set(f"Mikrofon konnte nicht geöffnet werden: {exc}")

    def _close_meter_stream(self) -> None:
        stream, self._meter_stream = self._meter_stream, None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                logger.exception("Error closing meter stream")

    def _meter_callback(self, indata, frames, time_info, status) -> None:
        try:
            rms = float(np.sqrt(np.mean(np.square(indata))))
        except Exception:
            rms = 0.0
        with self._meter_lock:
            self._meter_level = rms

    def _schedule_meter_update(self) -> None:
        with self._meter_lock:
            level = self._meter_level
        percent = max(0.0, min(100.0, level * _METER_SCALE))
        try:
            self._meter["value"] = percent
        except tk.TclError:
            return  # window already destroyed
        self._root.after(_METER_UPDATE_MS, self._schedule_meter_update)

    def _on_device_changed(self, event=None) -> None:
        self._open_meter_stream_for_selection()

    # -- hotkey capture ----------------------------------------------------

    def _start_hotkey_capture(self) -> None:
        if self._capturing_hotkey:
            return
        self._capturing_hotkey = True
        self._hotkey_var.set("Taste drücken…")
        self._capture_button.state(["disabled"])

        def _on_press(key) -> bool:
            name = self._pynput_key_to_name(key)
            self._root.after(0, self._finish_hotkey_capture, name)
            return False  # stop the listener after the first key

        try:
            listener = keyboard.Listener(on_press=_on_press)
            self._key_listener = listener
            listener.start()
        except Exception:
            logger.exception("Failed to start hotkey capture listener")
            self._capturing_hotkey = False
            self._hotkey_var.set(str(self._config.get("hotkey", "f9")))
            self._capture_button.state(["!disabled"])

    @staticmethod
    def _pynput_key_to_name(key) -> str:
        try:
            if isinstance(key, keyboard.KeyCode):
                if key.char:
                    return key.char.lower()
                return f"vk{key.vk}"
            return key.name
        except Exception:
            logger.exception("Could not resolve captured key to a name")
            return str(key)

    def _finish_hotkey_capture(self, name: str) -> None:
        self._capturing_hotkey = False
        self._pending_hotkey = name
        self._hotkey_var.set(name)
        self._capture_button.state(["!disabled"])
        self._key_listener = None

    # -- save ---------------------------------------------------------------

    def _on_save(self) -> None:
        hotkey = self._pending_hotkey if self._pending_hotkey is not None else self._hotkey_var.get()
        device = self._selected_device_index()
        cleanup_backend = self._cleanup_backend_var.get()
        try:
            self._write_config(hotkey, device, cleanup_backend)
        except Exception as exc:
            logger.exception("Failed to save config.json")
            self._status_var.set(f"Fehler beim Speichern: {exc}")
            return
        self._status_var.set("Gespeichert — läuft die App, übernimmt sie es automatisch.")

    @staticmethod
    def _write_config(hotkey: str, device: Optional[int], cleanup_backend: str) -> None:
        config_module.save_config_partial({
            "hotkey": hotkey, "audio": {"device": device},
            "cleanup": {"backend": cleanup_backend},
        })

    # -- lifecycle ------------------------------------------------------------

    def _on_close(self) -> None:
        self._close_meter_stream()
        if self._key_listener is not None:
            try:
                self._key_listener.stop()
            except Exception:
                logger.debug("Error stopping key listener on close", exc_info=True)
        self._root.destroy()


def _ensure_app_running() -> None:
    """Starts the main PushScribe app as a detached process if it is not
    already running. The app's single-instance mutex makes this a no-op when
    it is — so the settings window can always fire-and-forget, and the user
    never has to care about start order.
    """
    import subprocess
    import sys
    from pathlib import Path

    project_root = Path(__file__).resolve().parent.parent
    try:
        subprocess.Popen(
            [sys.executable, "-m", "src.app"],
            cwd=str(project_root),
            creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
        )
        logger.info("Ensured main app is running (duplicate instances exit on their own)")
    except Exception:
        logger.exception("Could not auto-start the main PushScribe app")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    _ensure_app_running()
    root = tk.Tk()
    SettingsWindow(root)
    root.mainloop()


if __name__ == "__main__":
    main()
