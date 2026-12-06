"""PushScribe application entry point.

Wires hotkey -> recorder -> transcriber -> cleanup -> injector together and
drives the idle -> recording -> processing -> idle state machine. Every
stage of a dictation cycle is wrapped in try/except and logged: no single
failure may kill the app. Recording capture and transcription always run on
a background thread, never on a pynput listener/hook thread.

The tray icon (``ui.py``) and the optional on-screen recording overlay
(``overlay.py``) both mirror every state transition; the overlay is
comfort-only and disabling it (``ui.overlay: false`` in config.json, restart
required) never affects the dictation cycle itself.
"""
from __future__ import annotations

import logging
import logging.handlers
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from . import config as config_module
from .autostart import set_autostart
from .history import append_entry
from .storage import write_json_atomic
from .cleanup import Cleaner
from .hotkey import HotkeyListener
from .injector import Injector
from .livetyper import LiveTyper
from .overlay import RecordingOverlay
from .preview import LivePreview
from .recorder import Recorder
from .transcriber import Transcriber
from .ui import TrayUI

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOG_PATH = PROJECT_ROOT / "pushscribe.log"

CONFIG_WATCH_INTERVAL_SECONDS = 2.0

logger = logging.getLogger("pushscribe")


def _setup_logging() -> None:
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)

    file_handler = logging.handlers.RotatingFileHandler(
        LOG_PATH, maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s"))
    root_logger.addHandler(file_handler)

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    root_logger.addHandler(stream_handler)


class PushScribeApp:
    def __init__(self, process_started: float | None = None) -> None:
        self._process_started = process_started if process_started is not None else time.perf_counter()
        self.models_ready = threading.Event()
        self.preview_ready = threading.Event()
        self._model_failed = threading.Event()
        self._duration_ms = 0
        self._config = config_module.load_config()
        self._enabled = True
        self._state_lock = threading.RLock()
        self._state = "idle"

        self._recorder = self._build_recorder()
        self._cleaner = self._build_cleaner()
        self._injector = self._build_injector()
        self._transcriber = Transcriber(
            self._config["model"], self._config["device"], self._config["language"]
        )
        self._preview: Optional[LivePreview] = self._build_preview()
        self._live_typer: Optional[LiveTyper] = self._build_live_typer()
        self._typer_active_for_recording = False
        self._preview_active_for_recording = False

        self._hotkey: Optional[HotkeyListener] = None
        self._stop_watcher = threading.Event()
        self._ui = TrayUI(
            on_toggle_enabled=self._on_toggle_enabled,
            on_open_history=lambda: self._on_open_settings("--page", "history"),
            on_open_settings=self._on_open_settings,
            on_open_log=self._on_open_log,
            on_quit=self._on_quit,
            log_path=LOG_PATH,
        )
        self._overlay: Optional[RecordingOverlay] = None

    # -- builders reflecting current config ---------------------------------

    def _build_recorder(self) -> Recorder:
        audio_cfg = self._config["audio"]
        return Recorder(
            sample_rate=audio_cfg["sampleRate"],
            min_ms=audio_cfg["minMs"],
            max_seconds=audio_cfg["maxSeconds"],
            device=audio_cfg.get("device"),
            pre_roll_ms=audio_cfg.get("preRollMs", 500),
        )

    def _reload_recorder(self) -> None:
        """Swaps the live Recorder for one matching the current ``audio``
        config (called from ``_on_reload_config`` after ``self._config`` has
        already been updated to the new config).

        The persistent input stream holds the microphone device open, so the
        old Recorder MUST be closed before the new one opens — otherwise the
        old stream keeps the previous device (or the same device twice)
        open underneath the new one. Order: build the new Recorder object
        first (this does not touch the device yet), then close the old one
        (releases the device), then open the new one (acquires it) — this
        ordering avoids a window where neither or both hold the device.
        """
        old_recorder = self._recorder
        self._recorder = self._build_recorder()
        try:
            old_recorder.close()
        except Exception:
            logger.exception("Error closing previous recorder during config reload")
        self._recorder.open()

    def _build_cleaner(self) -> Cleaner:
        cleanup_cfg = self._config["cleanup"]
        backend = cleanup_cfg.get("backend", "haiku")
        logger.info("Building cleaner (cleanup.backend=%s)", backend)
        return Cleaner(
            enabled=cleanup_cfg["enabled"],
            model=cleanup_cfg["model"],
            timeout_seconds=cleanup_cfg["timeoutSeconds"],
            backend=backend,
            env_file=cleanup_cfg.get("envFile"),
        )

    def _build_injector(self) -> Injector:
        return Injector(restore_clipboard_after_ms=self._config["paste"]["restoreClipboardAfterMs"])

    def _build_overlay(self) -> Optional[RecordingOverlay]:
        if not self._config.get("ui", {}).get("overlay", True):
            return None
        try:
            return RecordingOverlay()
        except Exception:
            logger.exception("Failed to start recording overlay; continuing without it")
            return None

    def _build_preview(self) -> Optional[LivePreview]:
        live_cfg = self._config.get("livePreview", {})
        if not live_cfg.get("enabled", True):
            return None
        try:
            return LivePreview(
                model_name=live_cfg.get("model", "small"),
                device=self._config["device"],
                language=self._config["language"],
                interval_ms=live_cfg.get("intervalMs", 800),
            )
        except Exception:
            logger.exception("Failed to construct LivePreview; continuing without live preview")
            return None

    def _build_live_typer(self) -> Optional[LiveTyper]:
        live_cfg = self._config.get("livePreview", {})
        if not live_cfg.get("enabled", True):
            return None
        try:
            return LiveTyper(replace_on_final=live_cfg.get("replaceOnFinal", True))
        except Exception:
            logger.exception("Failed to construct LiveTyper; continuing without live typing")
            return None

    def _live_preview_mode(self) -> str:
        return self._config.get("livePreview", {}).get("mode", "type")

    # -- lifecycle ------------------------------------------------------------

    def start(self) -> None:
        logger.info("Starting PushScribe ...")
        self._publish_state()
        self._recorder.open()
        self._hotkey = HotkeyListener(
            self._config["hotkey"], on_start=self._on_hotkey_start,
            on_stop=self._on_hotkey_stop, mode=self._config["hotkeyMode"],
        )
        self._hotkey.start()
        logger.info("Hotkey active after %.1fs", time.perf_counter() - self._process_started)
        threading.Thread(target=self._watch_config_file, daemon=True).start()
        threading.Thread(target=self._load_models, name="pushscribe-model-loader", daemon=True).start()
        self._overlay = self._build_overlay()
        self._set_overlay_state(self._state)
        self._sync_autostart()
        if not self._config["setupComplete"] and not os.environ.get("PUSHSCRIBE_SETTINGS_OPEN"):
            self._on_open_settings("--setup")
        try:
            self._ui.run()
        finally:
            self._on_quit()

    def _load_models(self) -> None:
        try:
            self._transcriber.load()
        except Exception:
            logger.exception("Transcription model loading failed")
            self._model_failed.set()
            self._publish_state()
            return
        self.models_ready.set()
        logger.info("Models ready after %.1fs", time.perf_counter() - self._process_started)
        self._publish_state()
        if not self._stop_watcher.is_set() and self._preview is not None:
            try:
                if self._preview.load():
                    self.preview_ready.set()
            except Exception:
                logger.exception("Preview model loading failed; continuing without preview")
            self._publish_state()

    def _sync_autostart(self) -> None:
        try:
            set_autostart(self._config["autostart"])
        except Exception:
            logger.exception("Failed to sync Windows autostart")

    def _publish_state(self) -> None:
        with self._state_lock:
            if self._stop_watcher.is_set():
                state = "stopped"
            elif self._model_failed.is_set():
                state = "error"
            elif self._state in ("recording", "processing"):
                state = self._state
            elif not self._enabled:
                state = "disabled"
            else:
                state = "idle" if self.models_ready.is_set() else "loading"
            self._ui.configure(self._config, self._enabled)
            self._ui.set_state(state)
            try:
                write_json_atomic(PROJECT_ROOT / "status.json", {
                    "state": state, "hotkey": self._config["hotkey"],
                    "hotkeyMode": self._config["hotkeyMode"],
                    "device": self._transcriber.active_device if self.models_ready.is_set() else None,
                    "modelsReady": self.models_ready.is_set(),
                    "previewReady": self.preview_ready.is_set(), "pid": os.getpid(),
                    "updatedAt": datetime.now(timezone.utc).isoformat(),
                })
            except Exception:
                logger.exception("Failed to write status.json")

    def _wait_for_models(self) -> bool:
        deadline = time.monotonic() + 300
        while not self.models_ready.is_set():
            if self._model_failed.is_set() or self._stop_watcher.is_set():
                logger.error("Discarding recording: model unavailable or app stopping")
                self._ui.beep_error()
                return False
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                logger.error("Timed out waiting 300 s for transcription model; discarding recording")
                self._ui.beep_error()
                return False
            self.models_ready.wait(min(remaining, 0.25))
        return not self._stop_watcher.is_set()

    # -- config file watcher (daemon thread, polls mtime) --------------------

    def _watch_config_file(self) -> None:
        last_mtime = self._config_mtime()
        while not self._stop_watcher.wait(CONFIG_WATCH_INTERVAL_SECONDS):
            self._publish_state()  # Heartbeat for the settings offline indicator.
            try:
                current_mtime = self._config_mtime()
            except Exception:
                logger.exception("Failed to stat config.json during watch poll")
                continue
            if current_mtime is not None and current_mtime != last_mtime:
                if self._state != "idle":
                    continue  # Apply changes after the current dictation finishes.
                logger.info("config.json changed on disk; reloading")
                try:
                    if self._on_reload_config():
                        last_mtime = current_mtime
                except Exception:
                    logger.exception("Config reload failed; will retry")

    @staticmethod
    def _config_mtime() -> Optional[float]:
        try:
            return config_module.CONFIG_PATH.stat().st_mtime
        except FileNotFoundError:
            return None

    # -- hotkey callbacks (already on a background thread, see hotkey.py) ----

    def _on_hotkey_start(self) -> None:
        if self._model_failed.is_set():
            self._ui.beep_error()
            return
        if not self._enabled or self._stop_watcher.is_set():
            return
        if not self._set_state("idle", "recording"):
            logger.debug("Ignoring hotkey start: not idle (state=%s)", self._state)
            return

        self._ui.beep_start()
        self._preview_active_for_recording = self.preview_ready.is_set()
        self._publish_state()
        self._set_overlay_state("recording")
        try:
            self._recorder.start()
        except Exception:
            logger.exception("Failed to start recording")
            self._ui.beep_error()
            self._set_state("recording", "idle")
            self._publish_state()
            self._set_overlay_state("idle")
            return

        if self._live_typer is not None:
            self._live_typer.reset()

        self._start_preview()

    def _start_preview(self) -> None:
        self._typer_active_for_recording = False
        if not self._preview_active_for_recording or self._preview is None:
            return
        try:
            if self._live_preview_mode() == "type" and self._live_typer is not None:
                self._typer_active_for_recording = True
                self._preview.start(self._recorder, self._live_typer.update)
            elif self._overlay is not None:
                # mode == "overlay" (or the typer failed to build): fall back
                # to the caption pill, unchanged from prior behavior.
                self._preview.start(self._recorder, self._overlay.set_preview_text)
        except Exception:
            logger.exception("Failed to start live preview; continuing without it")
            self._typer_active_for_recording = False

    def _stop_preview(self) -> None:
        if self._preview is None:
            return
        try:
            self._preview.stop()
        except Exception:
            logger.exception("Error stopping live preview")

    def _on_hotkey_stop(self) -> None:
        if self._state != "recording":
            return
        threading.Thread(target=self._process_recording, daemon=True).start()

    # -- dictation cycle: recording capture + transcription happen here ------

    def _process_recording(self) -> None:
        if not self._set_state("recording", "processing"):
            return
        self._publish_state()
        self._set_overlay_state("processing")
        try:
            self._stop_preview()  # release the GPU before the final pass

            audio = self._safe_stop_recording()
            if audio is None:
                # Discard path: if live-typing was active, its preview text
                # must still be erased even though there is no result to
                # paste.
                self._finish_or_inject("")
                return

            self._duration_ms = int(len(audio) * 1000 / self._config["audio"]["sampleRate"])
            if not self._wait_for_models():
                self._finish_or_inject("")
                return
            raw_text = self._safe_transcribe(audio)
            if not raw_text:
                self._finish_or_inject("")
                return

            final_text = self._safe_clean(raw_text)
            self._finish_or_inject(final_text)
        except Exception:
            logger.exception("Unexpected error in dictation cycle")
            self._ui.beep_error()
        finally:
            self._set_state("processing", "idle")
            self._publish_state()
            self._set_overlay_state("idle")

    def _safe_stop_recording(self):
        try:
            audio = self._recorder.stop()
        except Exception:
            logger.exception("Failed to stop recording")
            self._ui.beep_error()
            return None
        if audio is None:
            logger.info("Recording discarded (too short or empty)")
        return audio

    def _safe_transcribe(self, audio) -> str:
        try:
            text = self._transcriber.transcribe(audio)
        except Exception:
            logger.exception("Transcription failed")
            self._ui.beep_error()
            return ""
        if not text:
            logger.info("Empty transcription result")
        return text

    def _safe_clean(self, raw_text: str) -> str:
        try:
            return self._cleaner.clean(raw_text)
        except Exception:
            # Cleaner.clean() already catches everything internally; this is
            # an extra safety net so a bug there can never break dictation.
            logger.exception("Cleanup raised unexpectedly; using raw text")
            return raw_text

    def _safe_inject(self, text: str) -> None:
        try:
            if self._injector.inject(text):
                append_entry(text, self._duration_ms, self._config)
                logger.info("Injected %d characters", len(text))
            else:
                self._ui.beep_error()
        except Exception:
            logger.exception("Injection failed")
            self._ui.beep_error()

    def _finish_or_inject(self, final_text: str) -> None:
        """Delivers ``final_text`` (which may be empty on a discarded
        recording) the right way depending on whether live-typing drove this
        recording: through ``LiveTyper.finish`` (which itself decides
        whether to erase/replace the live-typed preview) if it did,
        otherwise through the normal paste-based injector.
        """
        if self._stop_watcher.is_set():
            return
        if self._typer_active_for_recording and self._live_typer is not None:
            self._safe_typer_finish(final_text)
        elif final_text:
            self._safe_inject(final_text)

    def _safe_typer_finish(self, final_text: str) -> None:
        try:
            if self._live_typer.finish(final_text, self._injector):
                append_entry(final_text, self._duration_ms, self._config)
        except Exception:
            # LiveTyper.finish() already catches everything internally; this
            # is an extra safety net so a bug there can never break dictation.
            logger.exception("LiveTyper.finish raised unexpectedly")
            self._ui.beep_error()

    # -- state machine helper --------------------------------------------------

    def _set_state(self, expected: str, new_state: str) -> bool:
        with self._state_lock:
            if self._state != expected:
                return False
            self._state = new_state
            self._publish_state()
            return True

    def _set_overlay_state(self, state: str) -> None:
        if self._overlay is not None:
            self._overlay.set_state(state)

    # -- tray menu handlers --------------------------------------------------

    def _on_toggle_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        self._publish_state()
        logger.info("PushScribe %s", "enabled" if enabled else "disabled")

    def _on_reload_config(self) -> bool:
        with self._state_lock:
            if self._state != "idle" or self._stop_watcher.is_set():
                return False
            return self._reload_config_locked()

    def _reload_config_locked(self) -> bool:
        try:
            new_config = config_module.load_config()
        except Exception:
            logger.exception("Failed to reload config.json; keeping current config")
            return False

        if (
            new_config["model"] != self._config["model"]
            or new_config["device"] != self._config["device"]
        ):
            logger.warning("Model/device change in config.json requires an app restart to take effect")

        hotkey_changed = any(new_config[key] != self._config[key] for key in ("hotkey", "hotkeyMode"))
        audio_changed = new_config["audio"] != self._config["audio"]

        old_overlay_enabled = self._config.get("ui", {}).get("overlay", True)
        new_overlay_enabled = new_config.get("ui", {}).get("overlay", True)
        if new_overlay_enabled != old_overlay_enabled:
            logger.warning(
                "ui.overlay change in config.json requires an app restart to take effect"
            )

        old_preview_cfg = self._config.get("livePreview", {})
        new_preview_cfg = new_config.get("livePreview", {})
        if new_preview_cfg != old_preview_cfg:
            logger.warning(
                "livePreview change in config.json requires an app restart to take effect"
            )

        old_config = self._config
        self._config = new_config
        if audio_changed:
            self._reload_recorder()
        self._cleaner = self._build_cleaner()
        self._injector = self._build_injector()
        self._transcriber.set_language(self._config["language"])

        if hotkey_changed:
            if not self._restart_hotkey_listener():
                self._config["hotkey"] = old_config["hotkey"]
                self._config["hotkeyMode"] = old_config["hotkeyMode"]

        self._sync_autostart()
        self._publish_state()
        logger.info("Config reloaded")
        return True

    def _restart_hotkey_listener(self) -> bool:
        """Swaps the live HotkeyListener for one matching the new
        ``hotkey`` config value. Never leaves the app without a working
        listener: if building the new one fails (e.g. invalid key name),
        the previous listener keeps running and a warning is logged.
        """
        old_hotkey = self._hotkey
        try:
            new_hotkey = HotkeyListener(
                self._config["hotkey"], on_start=self._on_hotkey_start, on_stop=self._on_hotkey_stop, mode=self._config["hotkeyMode"]
            )
            new_hotkey.start()
        except Exception:
            logger.exception(
                "Failed to start listener for new hotkey %r; keeping previous hotkey",
                self._config["hotkey"],
            )
            return False

        self._hotkey = new_hotkey
        if old_hotkey is not None:
            try:
                old_hotkey.stop()
            except Exception:
                logger.exception("Error stopping previous hotkey listener")
        logger.info("Hotkey listener restarted with hotkey=%s", self._config["hotkey"])
        return True

    def _on_open_log(self) -> None:
        try:
            os.startfile(str(LOG_PATH))  # noqa: S606 - user-triggered, fixed local path
        except Exception:
            logger.exception("Failed to open log file")

    def _on_open_settings(self, *args: str) -> None:
        try:
            subprocess.Popen(
                [sys.executable, "-m", "src.settings", *args],
                cwd=str(PROJECT_ROOT),
                creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
            )
        except Exception:
            logger.exception("Failed to launch settings window")

    def _on_quit(self) -> None:
        if self._stop_watcher.is_set():
            return
        logger.info("Shutting down PushScribe ...")
        self._stop_watcher.set()
        self._publish_state()
        if self._hotkey is not None:
            self._hotkey.stop()
        if self._preview is not None:
            self._preview.stop()
        if self._overlay is not None:
            self._overlay.stop()
        try:
            self._recorder.close()
        except Exception:
            logger.exception("Error closing recorder during shutdown")


def _acquire_single_instance_lock():
    """Creates a named mutex so only one PushScribe instance runs at a time.

    Returns the mutex handle (which must stay referenced for the process
    lifetime) or ``None`` if another instance already holds it. This makes
    every launcher path (cmd script, settings window, shortcut) idempotent:
    starting the app while it is already running is a silent no-op.
    """
    import win32api
    import win32event
    import winerror

    handle = win32event.CreateMutex(None, False, "PushScribe")
    if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
        return None
    return handle


def main() -> None:
    process_started = time.perf_counter()
    _setup_logging()
    lock = _acquire_single_instance_lock()
    if lock is None:
        logger.info("PushScribe is already running; this instance exits.")
        return
    try:
        app = PushScribeApp(process_started)
        app.start()
    except Exception:
        logger.exception("PushScribe crashed during startup")
        sys.exit(1)


if __name__ == "__main__":
    main()
