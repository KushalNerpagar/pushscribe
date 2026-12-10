"""Local pywebview settings UI. Hardware dependencies are imported on demand."""
from __future__ import annotations

import argparse
import json
import logging
import os
import threading
from datetime import datetime, timezone

from . import config as config_module
from .history import load_history, clear_history
from .i18n import STRINGS

logger = logging.getLogger(__name__)


def list_input_devices():
    try:
        import sounddevice as sd
        default = sd.default.device[0]
        return [{"index": i, "name": d["name"], "is_default": i == default}
                for i, d in enumerate(sd.query_devices()) if d["max_input_channels"] > 0]
    except Exception:
        logger.exception("Failed to query audio devices")
        return []


def _resolve_current_selection(devices, configured_device):
    for i, device in enumerate(devices):
        if not isinstance(configured_device, bool) and (device["index"] == configured_device or
                isinstance(configured_device, str) and configured_device.lower() in device["name"].lower()):
            return i
    return next((i for i, d in enumerate(devices) if d["is_default"]), 0 if devices else -1)


def _pid_alive(pid):
    if not isinstance(pid, int) or pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        try:
            code = wintypes.DWORD()
            return bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def read_status():
    path = config_module.PROJECT_ROOT / "status.json"
    if not path.exists():
        return {"state": "offline", "modelsReady": False}
    try:
        status = json.loads(path.read_text(encoding="utf-8"))
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(status["updatedAt"])).total_seconds()
        if age > 5 or age < -5 or not _pid_alive(status.get("pid")) or status["state"] == "stopped":
            status.update(state="offline", modelsReady=False)
        return status
    except Exception:
        logger.exception("Failed to read application status")
        return {"state": "offline", "modelsReady": False}


class SettingsAPI:
    def __init__(self, setup=False, page="settings"):
        self.setup, self.page = setup, page
        self._lock = threading.RLock()
        self._stream = None
        self._device = object()
        self._level = 0.0
        self._meter_error = ""
        self._closed = threading.Event()
        self._capture_lock = threading.Lock()

    def get_state(self):
        from .autostart import is_autostart_enabled
        with self._lock:
            return {"config": config_module.load_config(), "status": read_status(),
                    "strings": STRINGS, "devices": list_input_devices(),
                    "autostart": is_autostart_enabled(), "setup": self.setup,
                    "page": self.page, "meterError": self._meter_error}

    def set_config(self, patch):
        with self._lock:
            try:
                if not isinstance(patch, dict):
                    raise ValueError("Config patch must be an object")
                if "hotkey" in patch:
                    config_module.parse_hotkey(patch["hotkey"])
                for key, allowed in (("uiLanguage", ("en", "de", "es", "fr")), ("hotkeyMode", ("hold", "toggle"))):
                    if key in patch and patch[key] not in allowed:
                        raise ValueError("Invalid " + key)
                if "autostart" in patch:
                    from .autostart import set_autostart
                    set_autostart(bool(patch["autostart"]))
                config_module.save_config_partial(patch)
                if "audio" in patch:
                    self._close_stream()
                    self._device = object()
                return config_module.load_config()
            except Exception:
                logger.exception("Settings update failed")
                raise

    def _close_stream(self):
        stream, self._stream = self._stream, None
        self._level = 0.0
        if stream is not None:
            try:
                stream.stop()
            finally:
                stream.close()

    def get_level(self):
        with self._lock:
            if self._closed.is_set():
                return 0
            device = config_module.load_config()["audio"]["device"]
            if device != self._device:
                self._close_stream()
                self._device = device
                try:
                    import numpy as np
                    import sounddevice as sd
                    def callback(data, frames, timing, status):
                        if status:
                            logger.warning("Settings microphone: %s", status)
                        self._level = min(100.0, max(0.0, float(np.sqrt(np.mean(data * data))) * 400))
                    self._stream = sd.InputStream(device=device, channels=1, samplerate=16000,
                                                  blocksize=512, dtype="float32", callback=callback)
                    self._stream.start()
                    self._meter_error = ""
                except Exception as exc:
                    logger.exception("Failed to open settings microphone")
                    self._meter_error = str(exc)
                    self._close_stream()
            return self._level

    def stop_meter(self):
        with self._lock:
            self._close_stream()
            self._device = object()

    def capture_hotkey(self):
        from pynput import keyboard, mouse
        if not self._capture_lock.acquire(blocking=False):
            raise RuntimeError("Hotkey capture already active")
        event, result, listeners = threading.Event(), [], []
        def accept(name):
            if not event.is_set():
                result.append(name)
                event.set()
            return False
        def key_press(key):
            if isinstance(key, keyboard.KeyCode):
                return accept(key.char.lower() if key.char else f"vk{key.vk}")
            return accept(key.name)
        def click(x, y, button, pressed):
            if pressed and button.name in ("x1", "x2", "middle"):
                return accept("mouse:" + button.name)
        try:
            listeners = [keyboard.Listener(on_press=key_press), mouse.Listener(on_click=click)]
            for listener in listeners:
                listener.start()
            for _ in range(600):
                if event.wait(0.1):
                    return result[0]
                if self._closed.is_set():
                    return None
            return None
        except Exception:
            logger.exception("Hotkey capture failed")
            raise
        finally:
            for listener in listeners:
                listener.stop()
            self._capture_lock.release()

    def get_history(self):
        return load_history()

    def clear_history(self):
        clear_history()

    def copy_text(self, text):
        try:
            from .injector import write_clipboard_text
            write_clipboard_text(text)
        except Exception:
            logger.exception("Could not copy history text")
            raise

    def finish_setup(self):
        self.set_config({"setupComplete": True})
        self.setup = False

    def close(self):
        self._closed.set()
        try:
            self.stop_meter()
        except Exception:
            logger.exception("Could not close settings microphone")


def _style_windows_titlebar():
    """Apply native decorations after the settings HWND has been shown."""
    if os.name != "nt":
        return
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
        user32.EnumWindows.restype = wintypes.BOOL
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        handles = []

        @callback_type
        def find_window(hwnd, _):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == os.getpid():
                title = ctypes.create_unicode_buffer(256)
                user32.GetWindowTextW(hwnd, title, len(title))
                if title.value == "PushScribe":
                    handles.append(hwnd)
                    return False
            return True

        user32.EnumWindows(find_window, 0)
        if not handles:
            raise RuntimeError("PushScribe HWND not found in this process")
        hwnd = handles[0]
    except Exception:
        logger.exception("Could not find settings window for native styling")
        return

    try:
        dwm = ctypes.WinDLL("dwmapi")
        dwm.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD,
                                             ctypes.c_void_p, wintypes.DWORD]
        dwm.DwmSetWindowAttribute.restype = ctypes.c_long
        enabled = wintypes.BOOL(True)
        for attribute in (20, 19):
            result = dwm.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(enabled), ctypes.sizeof(enabled))
            if result >= 0:
                break
        else:
            raise OSError(f"DwmSetWindowAttribute failed: {result:#x}")
    except Exception:
        logger.exception("Could not enable dark settings title bar")

    try:
        user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                                      ctypes.c_int, ctypes.c_int, wintypes.UINT]
        user32.LoadImageW.restype = wintypes.HANDLE
        user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.SendMessageW.restype = ctypes.c_ssize_t
        user32.GetSystemMetrics.argtypes = [ctypes.c_int]
        user32.GetSystemMetrics.restype = ctypes.c_int
        icon_path = (config_module.PROJECT_ROOT / "assets/pushscribe.ico").as_posix()
        # LR_LOADFROMFILE | LR_SHARED keeps the icons alive for the process lifetime.
        for kind, width_metric, height_metric in ((0, 49, 50), (1, 11, 12)):
            icon = user32.LoadImageW(None, icon_path, 1, user32.GetSystemMetrics(width_metric),
                                    user32.GetSystemMetrics(height_metric), 0x10 | 0x8000)
            if not icon:
                raise ctypes.WinError(ctypes.get_last_error())
            user32.SendMessageW(hwnd, 0x0080, kind, icon)  # WM_SETICON
    except Exception:
        logger.exception("Could not set settings window icon")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--setup", action="store_true")
    parser.add_argument("--page", choices=("settings", "history"), default="settings")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.FileHandler(config_module.PROJECT_ROOT / "settings.log", encoding="utf-8"),
                                  logging.StreamHandler()])
    if read_status()["state"] == "offline":
        import subprocess
        import sys
        try:
            subprocess.Popen([sys.executable, "-m", "src.app"],
                             cwd=config_module.PROJECT_ROOT.as_posix(),
                             env={**os.environ, "PUSHSCRIBE_SETTINGS_OPEN": "1"},
                             creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
        except Exception:
            logger.exception("Could not start PushScribe from settings")
    api = SettingsAPI(args.setup or not config_module.load_config()["setupComplete"], args.page)
    try:
        import webview
        window = webview.create_window("PushScribe", (config_module.PROJECT_ROOT / "src/webui/index.html").as_posix(),
                                       js_api=api, width=560, height=720, min_size=(400, 480),
                                       resizable=True, background_color="#080808")
        loaded = threading.Event()
        window.events.loaded += loaded.set
        window.events.shown += _style_windows_titlebar
        window.events.closed += api.close
        webview.start(gui="edgechromium")
        if not loaded.is_set():
            raise RuntimeError("WebView2 exited before loading the settings page")
    except Exception:
        logger.exception("pywebview/WebView2 failed; starting legacy Tk settings")
        api.close()
        from .settings_legacy import main as legacy_main
        legacy_main()
    finally:
        api.close()


if __name__ == "__main__":
    main()
