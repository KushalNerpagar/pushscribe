"""Microphone recording via sounddevice.

The input stream is opened **once** (:meth:`open`, called at app startup)
and stays open for the lifetime of the app (or until :meth:`close`). The
stream callback always writes into a small ring buffer holding the last
``~2`` seconds of audio (in RAM only, never written to disk or sent
anywhere) — this is what makes ``preRollMs`` of pre-roll possible: by the
time the user has pressed the push-to-talk hotkey, the audio spoken in the
~150-500ms of hotkey debounce/dispatch already exists in the ring buffer,
so :meth:`start` can splice it onto the front of the recording instead of
losing it.

Between :meth:`start` and :meth:`stop`, the callback additionally appends
every chunk to the active recording buffer (capped at ``max_seconds``, same
as before). Recordings shorter than ``min_ms`` are discarded (``stop()``
returns ``None``).
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from typing import Optional, Union

import numpy as np
import sounddevice as sd

logger = logging.getLogger(__name__)

# sounddevice natively accepts an int device index, a device-name substring,
# or None (system default) for the ``device=`` argument of InputStream — no
# extra resolution needed here, see sounddevice's _get_device_id / query_devices.
DeviceSelector = Union[int, str, None]

# snapshot() refuses to return buffers shorter than this — handing Whisper a
# few milliseconds of audio produces noisy/empty preview transcriptions.
_SNAPSHOT_MIN_SECONDS = 0.5

# How much audio the always-on ring buffer keeps in RAM, at most. Only needs
# to comfortably cover hotkey debounce + thread dispatch + (formerly) stream
# open latency, with headroom; never persisted or transmitted.
_RING_BUFFER_SECONDS = 2.0


def _take_last_frames(chunks: list[np.ndarray], n_frames: int) -> list[np.ndarray]:
    """Returns copies of the trailing ``n_frames`` frames from ``chunks`` (a
    chronologically ordered list of chunks), preserving chunk order.

    If ``chunks`` together hold fewer than ``n_frames`` frames, everything
    available is returned. Pure function: never mutates ``chunks`` or any
    array within it, and never aliases their memory in the result (every
    returned array is a fresh copy) — safe to call while the source ring
    buffer keeps mutating concurrently under a lock.
    """
    if n_frames <= 0:
        return []

    result: list[np.ndarray] = []
    remaining = n_frames
    for chunk in reversed(chunks):
        if remaining <= 0:
            break
        frames_in_chunk = chunk.shape[0]
        take = min(remaining, frames_in_chunk)
        piece = chunk[-take:].copy() if take < frames_in_chunk else chunk.copy()
        result.append(piece)
        remaining -= take
    result.reverse()
    return result


class Recorder:
    def __init__(
        self,
        sample_rate: int = 16000,
        min_ms: int = 300,
        max_seconds: int = 120,
        device: DeviceSelector = None,
        pre_roll_ms: int = 500,
    ):
        self._sample_rate = sample_rate
        self._min_ms = min_ms
        self._max_frames = int(sample_rate * max_seconds)
        self._device = device
        self._pre_roll_ms = pre_roll_ms

        self._stream: Optional[sd.InputStream] = None
        self._lock = threading.Lock()

        # Always-on pre-roll ring buffer, fed by the callback regardless of
        # whether a recording is in progress. Bounded to _RING_BUFFER_SECONDS
        # worth of frames; older audio is evicted as new audio arrives.
        self._ring_max_frames = int(sample_rate * _RING_BUFFER_SECONDS)
        self._ring: deque[np.ndarray] = deque()
        self._ring_frames = 0

        # Active-recording state (only populated between start() and stop()).
        self._recording = False
        self._chunks: list[np.ndarray] = []
        self._frame_count = 0
        self._capped = False
        self._start_time: Optional[float] = None

    # -- persistent stream lifecycle -----------------------------------------

    def open(self) -> None:
        """Opens and starts the persistent input stream. Call once at app
        startup (and again after :meth:`close` on a device change).

        No-op if already open. Never raises: if opening fails (e.g. the
        configured device is unplugged), it's logged and the stream is left
        closed — :meth:`start` retries opening lazily on the next hotkey
        press, so the app never stays permanently deaf to a mic that
        reappears later.
        """
        if self._stream is not None:
            return
        try:
            stream = sd.InputStream(
                samplerate=self._sample_rate,
                channels=1,
                dtype="float32",
                device=self._device,
                callback=self._callback,
            )
            stream.start()
        except Exception:
            logger.exception("Failed to open persistent audio stream (device=%r)", self._device)
            return
        self._stream = stream
        logger.debug("Persistent audio stream opened (device=%r)", self._device)

    def close(self) -> None:
        """Stops and closes the persistent stream and clears all buffers
        (ring + any in-progress recording). Safe to call even if never
        opened. Call on app quit, and before rebuilding a Recorder for a
        new device on config reload — otherwise the old stream keeps the
        old device open underneath the new one.
        """
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                logger.exception("Error closing audio stream")

        with self._lock:
            self._ring.clear()
            self._ring_frames = 0
            self._recording = False
            self._chunks = []
            self._frame_count = 0
            self._capped = False

        logger.debug("Persistent audio stream closed (device=%r)", self._device)

    # -- per-recording start/stop --------------------------------------------

    def start(self) -> None:
        """Marks the start of a recording. Does **not** open a stream (that
        already happened in :meth:`open`) — it just splices up to
        ``pre_roll_ms`` of already-buffered audio from the ring buffer onto
        the front of the recording, then flips the recording flag so the
        callback starts appending new audio too. Net effect: the effective
        capture start time is *before* the hotkey press, not after.

        If the persistent stream isn't open (closed, or a previous
        :meth:`open` failed), attempts a lazy re-open first so a
        since-reconnected microphone starts working again without needing
        an app restart.
        """
        if self._stream is None:
            logger.warning(
                "Audio stream not open at recording start; attempting lazy re-open (device=%r)",
                self._device,
            )
            self.open()

        with self._lock:
            pre_roll_frames = int(self._sample_rate * self._pre_roll_ms / 1000)
            pre_roll_chunks = _take_last_frames(list(self._ring), pre_roll_frames)
            self._chunks = pre_roll_chunks
            self._frame_count = sum(chunk.shape[0] for chunk in pre_roll_chunks)
            self._capped = False
            self._start_time = time.monotonic()
            self._recording = True
            captured_pre_roll_ms = (self._frame_count / self._sample_rate) * 1000

        logger.debug(
            "Recording started (device=%r, pre-roll captured=%.0f ms of %d ms configured)",
            self._device,
            captured_pre_roll_ms,
            self._pre_roll_ms,
        )

    def _callback(self, indata: np.ndarray, frames: int, time_info, status) -> None:
        if status:
            logger.debug("sounddevice status: %s", status)
        chunk = indata.copy()
        with self._lock:
            self._append_ring(chunk)

            if not self._recording or self._capped:
                return
            remaining = self._max_frames - self._frame_count
            if remaining <= 0:
                self._capped = True
                return
            piece = chunk[:remaining] if chunk.shape[0] > remaining else chunk
            self._chunks.append(piece)
            self._frame_count += piece.shape[0]
            if self._frame_count >= self._max_frames:
                self._capped = True
                logger.warning("Recording hit max_seconds cap; stopping capture")

    def _append_ring(self, chunk: np.ndarray) -> None:
        """Appends ``chunk`` to the pre-roll ring buffer and evicts the
        oldest audio until the buffer is back within its frame limit. Must
        be called with ``self._lock`` held.
        """
        self._ring.append(chunk)
        self._ring_frames += chunk.shape[0]
        while self._ring_frames > self._ring_max_frames:
            oldest = self._ring[0]
            excess = self._ring_frames - self._ring_max_frames
            if oldest.shape[0] <= excess:
                self._ring.popleft()
                self._ring_frames -= oldest.shape[0]
            else:
                self._ring[0] = oldest[excess:]
                self._ring_frames -= excess

    def snapshot(self) -> Optional[np.ndarray]:
        """Returns a copy of the audio captured so far during an
        in-progress recording, for live-preview transcription.

        Thread-safe and side-effect free: unlike :meth:`stop`, it never
        consumes/clears the internal buffer, so the eventual ``stop()`` call
        still sees everything. Returns ``None`` if no recording is in
        progress, or if less than ``_SNAPSHOT_MIN_SECONDS`` has been
        captured yet (too little audio to transcribe usefully).
        """
        with self._lock:
            if not self._recording:
                return None
            chunks = list(self._chunks)
        if not chunks:
            return None
        audio = np.concatenate(chunks, axis=0).reshape(-1).astype(np.float32)
        min_samples = int(self._sample_rate * _SNAPSHOT_MIN_SECONDS)
        if len(audio) < min_samples:
            return None
        return audio

    def stop(self) -> Optional[np.ndarray]:
        """Stops capture and returns the recorded audio (pre-roll included),
        or ``None`` if the recording was shorter than ``min_ms``. The
        persistent stream keeps running — only the recording flag is
        cleared — so the ring buffer keeps filling for the next ``start()``.
        """
        with self._lock:
            self._recording = False
            chunks = self._chunks
            self._chunks = []
            self._frame_count = 0
            self._capped = False
            start_time = self._start_time

        elapsed_ms = (time.monotonic() - start_time) * 1000 if start_time else 0.0
        logger.debug("Recording stopped after %.0f ms wall time", elapsed_ms)

        if not chunks:
            logger.info(
                "Recording discarded: 0 ms captured (device=%r)", self._device
            )
            return None

        audio = np.concatenate(chunks, axis=0).reshape(-1).astype(np.float32)
        duration_ms = (len(audio) / self._sample_rate) * 1000
        if duration_ms < self._min_ms:
            logger.info(
                "Recording discarded: %.0f ms captured < min %d ms (device=%r)",
                duration_ms,
                self._min_ms,
                self._device,
            )
            return None
        return audio
