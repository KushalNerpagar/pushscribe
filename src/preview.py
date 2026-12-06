"""Live transcription preview.

While the hotkey is held, :class:`LivePreview` periodically transcribes an
in-progress recording snapshot with a small, fast Whisper model and reports
the running text via a callback — for on-screen display only (see
``overlay.py``'s caption pill). The authoritative final transcript still
comes from the main model (``transcriber.py``) after the hotkey is
released; this module never influences that result.

Design constraints this class must uphold:

- Loading the preview model must never break the app if it fails (e.g. not
  enough VRAM): :meth:`load` catches everything and disables the preview
  permanently, logging why.
- Only ever one transcription pass in flight: the worker thread runs a
  strict "transcribe, then sleep the remainder of the interval" loop. If a
  pass takes longer than ``intervalMs``, the next snapshot is taken
  immediately afterwards — no queueing, no backlog.
- :meth:`stop` blocks (with a timeout) until the in-flight pass has
  finished, so the GPU is guaranteed free before the final transcription
  pass starts.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable, Optional

import numpy as np

from .recorder import Recorder
from .transcriber import Transcriber

logger = logging.getLogger(__name__)

_PREVIEW_BEAM_SIZE = 1
_STOP_JOIN_TIMEOUT_SECONDS = 3.0
_MIN_INTERVAL_MS = 100


class LivePreview:
    """Owns a second, lightweight :class:`Transcriber` used only for
    on-screen preview text while a recording is in progress.

    :meth:`load` must be called once at startup (after the main model is
    loaded). If it fails, :attr:`available` stays ``False`` and every other
    method becomes a safe no-op — the live preview never affects the main
    dictation pipeline.
    """

    def __init__(
        self,
        model_name: str,
        device: str,
        language: Optional[str],
        interval_ms: int = 800,
    ) -> None:
        self._model_name = model_name
        self._device = device
        self._language = language
        self._interval_seconds = max(interval_ms, _MIN_INTERVAL_MS) / 1000.0

        self._transcriber: Optional[Transcriber] = None
        self._available = False

        self._worker: Optional[threading.Thread] = None
        self._stop_event = threading.Event()

    @property
    def available(self) -> bool:
        return self._available

    # -- lifecycle -------------------------------------------------------

    def load(self) -> bool:
        """Loads the preview model. Safe to call once at startup; never
        raises. Returns whether the preview is usable.
        """
        try:
            transcriber = Transcriber(
                self._model_name,
                self._device,
                self._language,
                beam_size=_PREVIEW_BEAM_SIZE,
                condition_on_previous_text=False,
            )
            transcriber.load()
        except Exception:
            logger.exception(
                "LivePreview: failed to load preview model %r; live preview disabled",
                self._model_name,
            )
            self._transcriber = None
            self._available = False
            return False

        self._transcriber = transcriber
        self._available = True
        logger.info(
            "LivePreview ready (model=%s, device=%s)", self._model_name, transcriber.active_device
        )
        return True

    # -- per-recording start/stop -----------------------------------------

    def start(self, recorder: Recorder, on_text: Callable[[str], None]) -> None:
        """Starts the background worker that polls ``recorder.snapshot()``
        every ``interval_ms`` and reports transcribed text via
        ``on_text``. No-op if the preview model failed to load or a worker
        is already running.
        """
        if not self._available or self._transcriber is None:
            return
        if self._worker is not None and self._worker.is_alive():
            logger.debug("LivePreview.start() called while a worker is already running; ignoring")
            return

        self._stop_event.clear()
        self._worker = threading.Thread(
            target=self._run, args=(recorder, on_text), name="pushscribe-live-preview", daemon=True
        )
        self._worker.start()

    def stop(self) -> None:
        """Signals the worker to stop and blocks until it has finished its
        current transcription pass (if any), so the GPU is free before the
        final transcription pass starts. Safe to call even if no worker is
        running, or if the preview was never available.
        """
        self._stop_event.set()
        worker, self._worker = self._worker, None
        if worker is None:
            return
        worker.join(timeout=_STOP_JOIN_TIMEOUT_SECONDS)
        if worker.is_alive():
            logger.warning("LivePreview: worker did not stop within %.1fs timeout", _STOP_JOIN_TIMEOUT_SECONDS)

    # -- worker thread -----------------------------------------------------

    def _run(self, recorder: Recorder, on_text: Callable[[str], None]) -> None:
        while not self._stop_event.is_set():
            cycle_start = time.monotonic()
            try:
                snapshot = recorder.snapshot()
                if snapshot is not None:
                    text = self._transcribe(snapshot)
                    if text:
                        on_text(text)
            except Exception:
                logger.exception("LivePreview: error during preview cycle; skipping")

            if self._stop_event.is_set():
                break
            elapsed = time.monotonic() - cycle_start
            remaining = self._interval_seconds - elapsed
            if remaining > 0:
                self._stop_event.wait(remaining)

    def _transcribe(self, audio: np.ndarray) -> str:
        if self._transcriber is None:
            return ""
        return self._transcriber.transcribe(audio)
