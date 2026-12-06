"""Speech-to-text via faster-whisper, with automatic CUDA -> CPU fallback.

The model is loaded ONCE at startup (:meth:`Transcriber.load`), never
per-recording. ``device="auto"`` means: try CUDA first (loading the model
plus a 0.5s-silence smoke transcription), and on ANY failure fall back to
CPU/int8, logging why.
"""
from __future__ import annotations

import logging
import os
import platform
from pathlib import Path
from typing import Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from faster_whisper import WhisperModel

import numpy as np

logger = logging.getLogger(__name__)
_dll_handles = {}


def _add_nvidia_dll_dirs() -> None:
    """Registers the nvidia-cublas-cu12 / nvidia-cudnn-cu12 pip package DLL
    folders with the Windows DLL loader so CTranslate2 can find cuBLAS /
    cuDNN, per the CTranslate2 Windows pip-package convention. Safe to call
    even if the packages are not installed or we're not on Windows.
    """
    if platform.system() != "Windows":
        return
    try:
        import nvidia  # type: ignore
    except ImportError:
        logger.info(
            "nvidia-cublas-cu12 / nvidia-cudnn-cu12 not installed; "
            "CUDA DLLs must already be on PATH for GPU transcription to work"
        )
        return

    # nvidia-cublas-cu12 / nvidia-cudnn-cu12 install into a shared "nvidia"
    # namespace package (PEP 420, no __init__.py), so it has no single
    # __file__ — use __path__ (one entry per contributing site-packages dir).
    nvidia_roots = [Path(entry) for entry in getattr(nvidia, "__path__", [])]
    if not nvidia_roots:
        logger.warning("nvidia package found but has no resolvable __path__; skipping DLL setup")
        return

    for nvidia_root in nvidia_roots:
        for sub_package in ("cublas", "cudnn", "cuda_nvrtc"):
            bin_dir = nvidia_root / sub_package / "bin"
            if bin_dir.is_dir():
                try:
                    if bin_dir not in _dll_handles:
                        _dll_handles[bin_dir] = os.add_dll_directory(str(bin_dir))
                    logger.debug("Added CUDA DLL directory: %s", bin_dir)
                except (OSError, AttributeError) as exc:
                    logger.warning("Could not add DLL directory %s: %s", bin_dir, exc)


# Must run before faster_whisper/ctranslate2 is imported, since that import
# triggers loading of the CUDA-capable native extension on some platforms.

_SMOKE_TEST_SECONDS = 0.5


class Transcriber:
    def __init__(
        self,
        model_name: str,
        device: str,
        language: Optional[str],
        beam_size: int = 2,
        condition_on_previous_text: Optional[bool] = None,
    ):
        self._model_name = model_name
        self._configured_device = device
        self._language = None if (language is None or language == "auto") else language
        self._beam_size = beam_size
        # None means "don't override" -> faster-whisper's own default (True)
        # is used, matching the pre-existing (unparameterized) behavior.
        self._condition_on_previous_text = condition_on_previous_text
        self._model: Optional[WhisperModel] = None
        self._active_device = "unloaded"

    @property
    def active_device(self) -> str:
        return self._active_device

    def set_language(self, language: Optional[str]) -> None:
        """Updates the language used for future transcriptions (e.g. after a
        config reload). Does not require reloading the model.
        """
        self._language = None if (language is None or language == "auto") else language

    def load(self) -> None:
        """Loads the model once, resolving ``"auto"`` to cuda or cpu."""
        if self._configured_device == "auto":
            if not self._try_load_cuda():
                logger.info("Falling back to CPU/int8 for transcription")
                self._load_cpu()
        elif self._configured_device == "cuda":
            if not self._try_load_cuda():
                raise RuntimeError(
                    "CUDA device was explicitly requested in config but failed to initialize"
                )
        else:
            self._load_cpu()

    def _try_load_cuda(self) -> bool:
        try:
            _add_nvidia_dll_dirs()
            from faster_whisper import WhisperModel

            model = self._load_model(WhisperModel, "cuda", "int8_float16")
            self._smoke_test(model)
        except Exception as exc:
            logger.warning("CUDA transcriber init failed (%s); will fall back to CPU", exc)
            return False
        self._model = model
        self._active_device = "cuda"
        logger.info("Transcriber loaded on CUDA (int8_float16)")
        return True

    def _load_cpu(self) -> None:
        _add_nvidia_dll_dirs()
        from faster_whisper import WhisperModel

        model = self._load_model(WhisperModel, "cpu", "int8")
        self._smoke_test(model)
        self._model = model
        self._active_device = "cpu"
        logger.info("Transcriber loaded on CPU (int8)")

    def _load_model(self, factory, device, compute_type):
        try:
            return factory(self._model_name, device=device, compute_type=compute_type,
                           local_files_only=True)
        except Exception as exc:
            logger.info("Local model load failed (%s)", exc)
            logger.info("Model not cached; downloading %s", self._model_name)
            return factory(self._model_name, device=device, compute_type=compute_type)

    def _smoke_test(self, model: WhisperModel) -> None:
        silence = np.zeros(int(16000 * _SMOKE_TEST_SECONDS), dtype=np.float32)
        segments, _ = model.transcribe(silence, beam_size=1, language=self._language)
        list(segments)  # force generator evaluation so init/runtime failures surface now

    def transcribe(self, audio: np.ndarray) -> str:
        """Transcribes a mono float32 16kHz numpy buffer (e.g. from Recorder)."""
        return self._run_transcription(audio)

    def transcribe_file(self, path: str) -> str:
        """Transcribes a WAV file directly. Used by the selftest, which has
        no live microphone to record from.
        """
        return self._run_transcription(path)

    def _run_transcription(self, source) -> str:
        if self._model is None:
            raise RuntimeError("Transcriber.load() must be called before transcribing")
        kwargs: dict = {
            "language": self._language,
            "beam_size": self._beam_size,
            "vad_filter": True,
        }
        if self._condition_on_previous_text is not None:
            kwargs["condition_on_previous_text"] = self._condition_on_previous_text
        segments, _ = self._model.transcribe(source, **kwargs)
        parts = [segment.text.strip() for segment in segments if segment.text.strip()]
        return " ".join(parts).strip()
