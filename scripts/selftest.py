"""PushScribe selftest — verifies the pipeline without a live microphone or
an Anthropic API key.

Checks:
1. Transcription: synthesizes a WAV via Windows SAPI TTS and transcribes it
   with the real Transcriber (this triggers the CUDA->CPU fallback logic
   and, on first run, the faster-whisper model download).
2. Config parsing: defaults, the "mouse:x2" hotkey form, deep-merge.
3. Cleanup fallback: with no ANTHROPIC_API_KEY reachable, clean() must
   return the raw text unchanged and never raise.
4. Cleanup rules backend: the local regex-only cleanup (cleanup.backend =
   "rules") removes fillers and repairs artifacts, while never touching
   "um"/"er" (real German words).
5. Injector clipboard roundtrip: set + restore clipboard text, without
   sending Ctrl+V.

Run from the project root with the venv's interpreter:
    .venv/Scripts/python.exe scripts/selftest.py

Exit code 0 = all checks passed.
"""
from __future__ import annotations

import sys
import json
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np
from unittest.mock import Mock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

TARGET_WORDS = {"test", "push", "scribe", "system"}
TTS_TEXT = "This is a test of the push scribe system"


def _ok(message: str) -> None:
    print(f"[ OK ] {message}")


def _fail(message: str) -> None:
    print(f"[FAIL] {message}")


def _synthesize_wav(path: Path) -> None:
    """Uses Windows SAPI (via win32com, early-bound for correct enum
    constants) to synthesize TTS_TEXT into a 16 kHz mono WAV file.
    """
    import win32com.client

    sapi = win32com.client.gencache.EnsureDispatch("SAPI.SpVoice")
    stream = win32com.client.gencache.EnsureDispatch("SAPI.SpFileStream")
    stream.Format.Type = win32com.client.constants.SAFT16kHz16BitMono
    stream.Open(str(path), win32com.client.constants.SSFMCreateForWrite)
    sapi.AudioOutputStream = stream
    sapi.Speak(TTS_TEXT)
    stream.Close()


def check_transcription() -> bool:
    wav_path = Path(tempfile.gettempdir()) / "pushscribe_selftest.wav"
    try:
        _synthesize_wav(wav_path)
        if not wav_path.exists() or wav_path.stat().st_size == 0:
            _fail("Transcription: SAPI TTS did not produce a WAV file")
            return False

        with wave.open(str(wav_path), "rb") as wf:
            duration = wf.getnframes() / float(wf.getframerate())
        if duration <= 0:
            _fail("Transcription: generated WAV has zero duration")
            return False

        from src import config as config_module
        from src.transcriber import Transcriber

        cfg = config_module.load_config()
        transcriber = Transcriber(cfg["model"], cfg["device"], cfg["language"])
        transcriber.load()
        print(f"       transcriber device active: {transcriber.active_device}")

        text = transcriber.transcribe_file(str(wav_path))
        lowered = text.lower()
        matches = {word for word in TARGET_WORDS if word in lowered}
        print(f"       transcribed text: {text!r}")
        if len(matches) < 3:
            _fail(
                f"Transcription: only matched {sorted(matches)} of "
                f"{sorted(TARGET_WORDS)} in {text!r}"
            )
            return False
    except Exception as exc:
        _fail(f"Transcription: {exc!r}")
        return False
    finally:
        if wav_path.exists():
            try:
                wav_path.unlink()
            except OSError:
                pass

    _ok(f"Transcription (matched {sorted(matches)} of target words)")
    return True


def check_config_parsing() -> bool:
    try:
        from src import config as config_module

        # Load from a path that is guaranteed not to exist so this checks
        # DEFAULT_CONFIG rather than the live project config.json, which may
        # have been personalized (custom hotkey, mic, ...) via the
        # Einstellungen window and is not expected to match defaults.
        missing_config = Path(tempfile.gettempdir()) / "pushscribe_selftest_missing_config.json"
        if missing_config.exists():
            missing_config.unlink()

        cfg = config_module.load_config(path=missing_config)
        assert cfg["hotkey"] == "f9"
        assert cfg["audio"]["sampleRate"] == 16000

        kind, value = config_module.parse_hotkey("mouse:x2")
        assert (kind, value) == ("mouse", "x2"), (kind, value)

        kind, value = config_module.parse_hotkey("f9")
        assert (kind, value) == ("keyboard", "f9"), (kind, value)

        try:
            config_module.parse_hotkey("mouse:left")
            assert False, "expected ValueError for unsupported mouse button"
        except ValueError:
            pass

        merged = config_module._deep_merge(
            config_module.DEFAULT_CONFIG, {"cleanup": {"enabled": False}}
        )
        assert merged["cleanup"]["enabled"] is False
        assert merged["cleanup"]["model"] == config_module.DEFAULT_CONFIG["cleanup"]["model"]
    except Exception as exc:
        _fail(f"Config parsing: {exc!r}")
        return False

    _ok('Config parsing (defaults, "mouse:x2" hotkey form, deep-merge)')
    return True


def check_audio_device_config() -> bool:
    try:
        from src import config as config_module

        # Same rationale as check_config_parsing: load defaults from a path
        # guaranteed not to exist, not the live (possibly personalized)
        # project config.json.
        missing_config = Path(tempfile.gettempdir()) / "pushscribe_selftest_missing_config.json"
        if missing_config.exists():
            missing_config.unlink()

        cfg = config_module.load_config(path=missing_config)
        assert cfg["audio"]["device"] is None, cfg["audio"]["device"]

        merged_null = config_module._deep_merge(
            config_module.DEFAULT_CONFIG, {"audio": {"device": None}}
        )
        assert merged_null["audio"]["device"] is None

        merged_int = config_module._deep_merge(
            config_module.DEFAULT_CONFIG, {"audio": {"device": 3}}
        )
        assert merged_int["audio"]["device"] == 3, merged_int["audio"]["device"]

        merged_str = config_module._deep_merge(
            config_module.DEFAULT_CONFIG, {"audio": {"device": "Realtek"}}
        )
        assert merged_str["audio"]["device"] == "Realtek", merged_str["audio"]["device"]
        # unrelated defaults must survive the merge untouched
        assert merged_str["audio"]["sampleRate"] == 16000
    except Exception as exc:
        _fail(f"audio.device config parsing: {exc!r}")
        return False

    _ok("audio.device config parsing (null/int/string)")
    return True


def check_settings_module() -> bool:
    try:
        import src.settings as settings_module

        devices = settings_module.list_input_devices()
        assert isinstance(devices, list)
        for device in devices:
            assert {"index", "name", "is_default"} <= device.keys(), device

        # Selection-resolution helper must never raise for any config shape.
        resolved_none = settings_module._resolve_current_selection(devices, None)
        assert isinstance(resolved_none, int)
        resolved_str = settings_module._resolve_current_selection(devices, "nonexistent-device-xyz")
        assert isinstance(resolved_str, int)
        resolved_mouse_like = settings_module._resolve_current_selection([], None)
        assert resolved_mouse_like == -1
    except Exception as exc:
        _fail(f"settings module import/list_input_devices: {exc!r}")
        return False

    _ok(f"settings module importable (found {len(devices)} input device(s))")
    return True


def check_settings_write_config() -> bool:
    """Verifies SettingsWindow._write_config's merge logic: saving a new
    cleanup.backend must NEVER drop unrelated cleanup fields (model,
    timeoutSeconds, enabled) that already exist in config.json — only
    "backend" itself may change. Writes to a throwaway temp path (never the
    live project config.json) by monkeypatching config_module.CONFIG_PATH
    for the duration of the check.
    """
    import json as json_module

    try:
        import src.settings as settings_module
        from src import config as config_module

        temp_path = Path(tempfile.gettempdir()) / "pushscribe_selftest_config.json"
        original_config_path = config_module.CONFIG_PATH
        try:
            preexisting = {
                "hotkey": "f9",
                "audio": {"device": None},
                "cleanup": {
                    "enabled": True,
                    "backend": "haiku",
                    "model": "claude-haiku-4-5-20251001",
                    "timeoutSeconds": 6,
                },
            }
            config_module.write_json_atomic(temp_path, preexisting)

            config_module.CONFIG_PATH = temp_path
            __import__("src.settings_legacy", fromlist=["SettingsWindow"]).SettingsWindow._write_config("f9", None, "rules")

            with temp_path.open("r", encoding="utf-8") as fh:
                written = json_module.load(fh)
        finally:
            config_module.CONFIG_PATH = original_config_path
            if temp_path.exists():
                temp_path.unlink()

        assert written["cleanup"]["backend"] == "rules", written["cleanup"]
        assert written["cleanup"]["model"] == "claude-haiku-4-5-20251001", written["cleanup"]
        assert written["cleanup"]["timeoutSeconds"] == 6, written["cleanup"]
        assert written["cleanup"]["enabled"] is True, written["cleanup"]
    except Exception as exc:
        _fail(f"Settings _write_config cleanup-backend merge: {exc!r}")
        return False

    _ok("Settings _write_config preserves cleanup.model/timeoutSeconds/enabled when only backend changes")
    return True


def check_cleanup_fallback() -> bool:
    try:
        import src.cleanup as cleanup_module
        from src.cleanup import Cleaner

        with tempfile.TemporaryDirectory(prefix="pushscribe-cleanup-") as directory, \
                patch.object(cleanup_module, "PROJECT_ROOT", Path(directory)), \
                patch.dict(cleanup_module.os.environ, {}, clear=True):
            cleaner = Cleaner(enabled=True, model="claude-haiku-4-5-20251001", timeout_seconds=6)
            raw = "  this is a raw transcript with no key present  "
            result = cleaner.clean(raw)
            assert result == raw, f"expected raw passthrough, got {result!r}"
    except Exception as exc:
        _fail(f"Cleanup fallback: {exc!r}")
        return False

    _ok("Cleanup fallback (no reachable API key -> raw text returned, no exception)")
    return True


def check_cleanup_key_lookup() -> bool:
    try:
        import src.cleanup as cleanup_module

        with tempfile.TemporaryDirectory(prefix="pushscribe-keys-") as directory, \
                patch.object(cleanup_module, "PROJECT_ROOT", Path(directory)), \
                patch.dict(cleanup_module.os.environ, {}, clear=True):
            project_env = Path(directory) / ".env"
            configured_env = Path(directory) / "configured.env"
            project_env.write_text("ANTHROPIC_API_KEY=project-test-key\n", encoding="utf-8")
            configured_env.write_text(
                '# comment\nIGNORED=value\nANTHROPIC_API_KEY="configured-test-key"\n',
                encoding="utf-8",
            )
            cleanup_module.os.environ["ANTHROPIC_API_KEY"] = "environment-test-key"
            assert cleanup_module._read_api_key(configured_env) == "environment-test-key"
            del cleanup_module.os.environ["ANTHROPIC_API_KEY"]
            assert cleanup_module._read_api_key(configured_env) == "configured-test-key"
            assert cleanup_module._read_api_key() == "project-test-key"
            configured_env.write_text("ANTHROPIC_API_KEY=\n", encoding="utf-8")
            assert cleanup_module._read_api_key(configured_env) == "project-test-key"
            configured_env.unlink()
            assert cleanup_module._read_api_key(configured_env) == "project-test-key"
            project_env.unlink()
            assert cleanup_module._read_api_key(configured_env) is None
    except Exception as exc:
        _fail(f"Cleanup key lookup: {exc!r}")
        return False

    _ok("Cleanup key lookup (environment > envFile > project .env)")
    return True


def check_cleanup_rules_backend() -> bool:
    """Verifies the local regex-only cleanup backend (``cleanup.backend =
    "rules"``): fillers removed, artifacts repaired, and — critically — that
    "um" (German preposition) and "er" (German pronoun) are never touched.

    Uses fixed inputs/outputs constructed directly against ``Cleaner``, not
    the live ``config.json`` (same rationale as the config-parsing checks
    above: this must pass regardless of how the user has personalized their
    local config).
    """
    try:
        from src.cleanup import Cleaner

        cleaner = Cleaner(
            enabled=True,
            model="claude-haiku-4-5-20251001",
            timeout_seconds=6,
            backend="rules",
        )

        # Fillers removed, sentence-initial capitalization fixed, no
        # leftover double spaces or orphaned commas.
        case1_in = "Ähm, ich wollte äh sagen, dass das gut ist."
        case1_out = cleaner.clean(case1_in)
        assert case1_out == "Ich wollte sagen, dass das gut ist.", case1_out
        assert "  " not in case1_out, case1_out
        assert ", ," not in case1_out, case1_out

        # "um" and "er" are real German words (preposition / pronoun) and
        # must NEVER be treated as fillers -> sentence must be byte-for-byte
        # unchanged.
        case2_in = "Wir treffen uns um drei Uhr, und er kommt auch."
        case2_out = cleaner.clean(case2_in)
        assert case2_out == case2_in, (
            f"'um'/'er' must never be stripped as fillers, got {case2_out!r}"
        )

        # "uhm"/"hmm" removed; "like" and "So" are NOT fillers and must stay.
        case3_in = "So, uhm, this is like a test, hmm."
        case3_out = cleaner.clean(case3_in)
        assert case3_out == "So, this is like a test.", case3_out
        assert "like" in case3_out, case3_out
        assert case3_out.startswith("So"), case3_out
    except Exception as exc:
        _fail(f"Cleanup rules backend: {exc!r}")
        return False

    _ok("Cleanup rules backend (filler removal, um/er protected, artifact repair)")
    return True


def check_overlay_module() -> bool:
    """Verifies src.overlay imports cleanly and that ui.overlay config
    parsing behaves as expected. Deliberately does NOT construct a
    RecordingOverlay (that opens a real Tk window/thread) so this stays safe
    to run headless / in CI.

    Also verifies the mic-icon drawing function exists and that its accent
    color can never collide with the window's transparency key (which would
    silently punch a hole through the icon instead of drawing it) — without
    opening a window, this stays a static color-value check.
    """
    try:
        import src.overlay as overlay_module
        from src import config as config_module

        assert hasattr(overlay_module, "RecordingOverlay")

        cfg = config_module.load_config()
        assert cfg["ui"]["overlay"] is True

        merged_off = config_module._deep_merge(
            config_module.DEFAULT_CONFIG, {"ui": {"overlay": False}}
        )
        assert merged_off["ui"]["overlay"] is False
        # unrelated defaults must survive the merge untouched
        assert merged_off["hotkey"] == config_module.DEFAULT_CONFIG["hotkey"]

        merged_default = config_module._deep_merge(config_module.DEFAULT_CONFIG, {})
        assert merged_default["ui"]["overlay"] is True

        # Mic-icon drawing function exists and is callable (no window opened
        # here; the actual canvas drawing is only exercised at runtime).
        assert hasattr(overlay_module, "_draw_mic_icon")
        assert callable(overlay_module._draw_mic_icon)

        # State capsule colors match the recording/processing spec.
        assert overlay_module._STATE_COLORS["recording"] == "#E8280B"
        assert overlay_module._STATE_COLORS["processing"] == "#F0961E"

        # The paper-white accent (bracket/stem/foot) must never equal the
        # window's transparency key, or those shapes would become invisible.
        assert overlay_module._MIC_ACCENT_COLOR == "#F0EDE8"
        assert overlay_module._MIC_ACCENT_COLOR.lower() != overlay_module._TRANSPARENT_KEY.lower()
        for state_color in overlay_module._STATE_COLORS.values():
            assert state_color.lower() != overlay_module._TRANSPARENT_KEY.lower()
    except Exception as exc:
        _fail(f"Overlay module / ui.overlay config: {exc!r}")
        return False

    _ok("Overlay module importable + ui.overlay config parsing + mic-icon draw fn (no window opened)")
    return True


def check_recorder_snapshot() -> bool:
    """Verifies ``Recorder.snapshot()`` returns ``None`` when no recording
    is in progress. The positive case (snapshot returns audio mid-recording)
    needs a live microphone stream and is exercised manually, not here.
    """
    try:
        from src.recorder import Recorder

        recorder = Recorder()
        result = recorder.snapshot()
        assert result is None, f"expected None when not recording, got {result!r}"
    except Exception as exc:
        _fail(f"Recorder.snapshot(): {exc!r}")
        return False

    _ok("Recorder.snapshot() returns None when not recording")
    return True


def check_recorder_ring_buffer() -> bool:
    """Verifies the pre-roll ring buffer core logic as pure data logic, with
    no real microphone / sounddevice stream involved: feeds synthetic
    chunks straight through ``Recorder._callback`` (the exact method
    sounddevice would invoke on the audio thread), then checks:

    (a) ``start()`` pulls at most ``preRollMs`` worth of frames from the
        ring buffer, and they are the *most recent* ones.
    (b) ``stop()`` returns the pre-roll audio followed by whatever chunks
        were fed after ``start()``, in the correct order.
    (c) the ring buffer never grows past its fixed ~2s cap, regardless of
        how much audio is fed through it.
    (d) ``snapshot()`` behavior is unchanged: ``None`` outside of an active
        recording (even once the persistent-stream callback has already
        started feeding data), and returns audio once recording + enough
        data has accumulated.
    """
    try:
        from src.recorder import Recorder, _take_last_frames

        sample_rate = 16000

        # -- _take_last_frames: pure helper, no Recorder involved -----------
        chunks = [
            np.full((100,), 1.0, dtype=np.float32),
            np.full((50,), 2.0, dtype=np.float32),
        ]

        fewer_than_last_chunk = _take_last_frames(chunks, 30)
        assert len(fewer_than_last_chunk) == 1 and fewer_than_last_chunk[0].shape[0] == 30
        assert np.all(fewer_than_last_chunk[0] == 2.0)

        spans_two_chunks = _take_last_frames(chunks, 120)
        assert sum(c.shape[0] for c in spans_two_chunks) == 120
        merged = np.concatenate(spans_two_chunks)
        assert np.all(merged[:70] == 1.0) and np.all(merged[70:] == 2.0)

        more_than_available = _take_last_frames(chunks, 1000)
        assert sum(c.shape[0] for c in more_than_available) == 150

        assert _take_last_frames(chunks, 0) == []

        # -- Recorder: feed the persistent-stream callback directly ---------
        # Never calls Recorder.open()/start()'s lazy-reopen path — this test
        # exercises only the ring-buffer/pre-roll data logic, so a sentinel
        # stands in for an "already open" stream to keep start() from
        # touching real sounddevice/hardware.
        recorder = Recorder(sample_rate=sample_rate, min_ms=0, max_seconds=120, pre_roll_ms=500)
        recorder._stream = object()
        chunk_frames = 1600  # 100 ms per chunk @ 16 kHz

        # (d) snapshot() stays None while audio is flowing through the
        # always-on callback but no hotkey press (start()) has happened yet
        # — mirrors a stream that's open before any recording begins.
        idle_chunk = np.full((chunk_frames, 1), 0.1, dtype=np.float32)
        recorder._callback(idle_chunk, chunk_frames, None, None)
        assert recorder.snapshot() is None

        # Feed 3s of distinguishable audio (value == chunk index) through the
        # callback before start() — more than the 2s ring cap, so only the
        # trailing 2s should survive internally.
        for i in range(30):  # 30 * 100ms = 3.0s
            chunk = np.full((chunk_frames, 1), float(i), dtype=np.float32)
            recorder._callback(chunk, chunk_frames, None, None)

        # (c) ring buffer never exceeds its ~2s cap, and is fully packed
        # after 3s+ of feed.
        assert recorder._ring_frames <= recorder._ring_max_frames, recorder._ring_frames
        assert recorder._ring_frames == recorder._ring_max_frames, recorder._ring_frames

        # (a) start() pulls exactly preRollMs (500ms = 8000 frames here) from
        # the ring, and they are the most recent samples (value 29.0, the
        # last chunk fed), not stale data from earlier in the 3s feed.
        recorder.start()
        expected_pre_roll_frames = int(sample_rate * 500 / 1000)
        assert recorder._frame_count == expected_pre_roll_frames, recorder._frame_count
        pre_roll_audio = np.concatenate(recorder._chunks, axis=0).reshape(-1)
        assert pre_roll_audio[-1] == 29.0, pre_roll_audio[-1]
        assert pre_roll_audio[0] == 25.0, pre_roll_audio[0]  # 5 chunks * 1600 = 8000 frames

        # (b) feed 2 more chunks "during" the recording; stop() must return
        # pre-roll + post-start chunks, concatenated in order.
        post_start_1 = np.full((800, 1), 100.0, dtype=np.float32)
        post_start_2 = np.full((800, 1), 200.0, dtype=np.float32)
        recorder._callback(post_start_1, 800, None, None)
        recorder._callback(post_start_2, 800, None, None)

        # (d) snapshot() now returns audio mid-recording, ending in the most
        # recently fed chunk.
        mid_snapshot = recorder.snapshot()
        assert mid_snapshot is not None
        assert mid_snapshot[-1] == 200.0

        result_audio = recorder.stop()
        assert result_audio is not None
        assert len(result_audio) == expected_pre_roll_frames + 800 + 800, len(result_audio)
        assert result_audio[expected_pre_roll_frames - 1] == 29.0
        assert result_audio[expected_pre_roll_frames] == 100.0
        assert result_audio[expected_pre_roll_frames + 800] == 200.0

        # (d) snapshot() unchanged: back to None once stop() has run.
        assert recorder.snapshot() is None

        # Ring buffer keeps accumulating after stop() — the persistent
        # stream is still "running" (callback still feeds it) even though no
        # recording is in progress.
        recorder._callback(np.full((100, 1), 999.0, dtype=np.float32), 100, None, None)
        assert recorder._ring_frames <= recorder._ring_max_frames
    except Exception as exc:
        _fail(f"Recorder ring buffer / pre-roll: {exc!r}")
        return False

    _ok(
        "Recorder ring buffer + pre-roll "
        "(start() pre-roll cap, stop() ordering, ring cap, snapshot unchanged)"
    )
    return True


def check_preview_module() -> bool:
    """Verifies src.preview imports cleanly and that livePreview config
    parsing/defaults/merge behave as expected. Deliberately does NOT load
    the preview model here (that's check_preview_transcription, which is
    slower and needs GPU/CPU time) so this stays fast.
    """
    try:
        import src.preview as preview_module
        from src import config as config_module

        assert hasattr(preview_module, "LivePreview")

        missing_config = Path(tempfile.gettempdir()) / "pushscribe_selftest_missing_config.json"
        if missing_config.exists():
            missing_config.unlink()

        default_cfg = config_module.load_config(path=missing_config)
        assert default_cfg["livePreview"]["enabled"] is True
        assert default_cfg["livePreview"]["model"] == "small"
        assert default_cfg["livePreview"]["intervalMs"] == 800

        merged = config_module._deep_merge(
            config_module.DEFAULT_CONFIG, {"livePreview": {"enabled": False}}
        )
        assert merged["livePreview"]["enabled"] is False
        # unrelated defaults must survive the merge untouched
        assert merged["livePreview"]["model"] == "small"
        assert merged["hotkey"] == config_module.DEFAULT_CONFIG["hotkey"]
    except Exception as exc:
        _fail(f"Preview module / livePreview config: {exc!r}")
        return False

    _ok("Preview module importable + livePreview config parsing")
    return True


def check_preview_transcription() -> bool:
    """Functional test of the preview model path: loads the "small"
    faster-whisper model (downloaded on first run, ~460MB) and transcribes
    the same synthesized SAPI clip used by check_transcription(), requiring
    at least 2 of the target words to show up. A smaller/faster model with
    beam_size=1 is expected to be somewhat less accurate than the main
    large-v3-turbo pass, hence the lower match bar (2 of 4 vs. 3 of 4).
    """
    wav_path = Path(tempfile.gettempdir()) / "pushscribe_selftest_preview.wav"
    try:
        _synthesize_wav(wav_path)
        if not wav_path.exists() or wav_path.stat().st_size == 0:
            _fail("Preview transcription: SAPI TTS did not produce a WAV file")
            return False

        from src.preview import LivePreview

        preview = LivePreview(model_name="small", device="auto", language="auto", interval_ms=800)
        if not preview.load():
            _fail("Preview transcription: preview model failed to load")
            return False

        # LivePreview only exposes a live-snapshot worker API by design; for
        # this functional check we reach into the Transcriber it loaded
        # internally to run the same file-based check check_transcription()
        # does (transcribe_file), same pattern the selftest already uses to
        # reach into other modules' internals for verification purposes.
        text = preview._transcriber.transcribe_file(str(wav_path))
        lowered = text.lower()
        matches = {word for word in TARGET_WORDS if word in lowered}
        print(f"       preview transcribed text: {text!r}")
        if len(matches) < 2:
            _fail(
                f"Preview transcription: only matched {sorted(matches)} of "
                f"{sorted(TARGET_WORDS)} in {text!r}"
            )
            return False
    except Exception as exc:
        _fail(f"Preview transcription: {exc!r}")
        return False
    finally:
        if wav_path.exists():
            try:
                wav_path.unlink()
            except OSError:
                pass

    _ok(f"Preview transcription (matched {sorted(matches)} of target words, model=small)")
    return True


class _FakeTypeBackend:
    """Collects typed strings instead of sending real keystrokes."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def __call__(self, text: str) -> None:
        self.calls.append(text)

    @property
    def typed_text(self) -> str:
        return "".join(self.calls)


class _FakeKeyController:
    """Collects backspace key events instead of sending real key events."""

    def __init__(self) -> None:
        self.backspace_count = 0

    def press(self, key) -> None:  # noqa: ANN001 - matches pynput's signature shape
        pass

    def release(self, key) -> None:  # noqa: ANN001
        self.backspace_count += 1


class _FakeInjector:
    """Collects injected (pasted) text instead of writing the clipboard /
    sending Ctrl+V.
    """

    def __init__(self) -> None:
        self.injected: list[str] = []

    def inject(self, text: str) -> None:
        self.injected.append(text)


def check_live_typer() -> bool:
    """Verifies LiveTyper's LocalAgreement-2 word-commit logic and its
    finish()/reset() behavior, entirely with fake backends — no real
    keystrokes are ever sent.
    """
    try:
        from src.livetyper import LiveTyper

        # -- growing hypothesis: words become committed one interval late ---
        backend = _FakeTypeBackend()
        typer = LiveTyper(type_text=backend, keyboard_controller=_FakeKeyController())

        typer.update("ich gehe")
        assert backend.typed_text == "", f"expected nothing typed yet, got {backend.typed_text!r}"

        typer.update("ich gehe heute")
        assert backend.typed_text == "ich gehe", f"expected 'ich gehe', got {backend.typed_text!r}"
        assert typer.typed_chars == len("ich gehe"), typer.typed_chars

        typer.update("ich gehe heute nach hause")
        assert backend.calls[-1] == " heute", f"expected new chunk ' heute', got {backend.calls[-1]!r}"
        assert backend.typed_text == "ich gehe heute", backend.typed_text
        assert typer.typed_chars == len("ich gehe heute"), typer.typed_chars

        # -- revision: only the common prefix word is ever committed --------
        backend2 = _FakeTypeBackend()
        typer2 = LiveTyper(type_text=backend2, keyboard_controller=_FakeKeyController())
        typer2.update("ich sehe")
        assert backend2.typed_text == "", backend2.typed_text
        typer2.update("ich gehe heute")
        assert backend2.typed_text == "ich", f"expected only 'ich' committed, got {backend2.typed_text!r}"

        # -- finish() with final_text: backspaces == typed_chars, then inject
        backend3 = _FakeTypeBackend()
        keys3 = _FakeKeyController()
        typer3 = LiveTyper(type_text=backend3, keyboard_controller=keys3)
        typer3.update("hallo")
        typer3.update("hallo welt")
        typer3.update("hallo welt schoen")  # 3rd pass confirms "welt" too
        assert backend3.typed_text == "hallo welt", backend3.typed_text
        typed_chars_before_finish = typer3.typed_chars
        assert typed_chars_before_finish > 0, typed_chars_before_finish

        injector3 = _FakeInjector()
        typer3.finish("Hallo Welt.", injector3)
        assert keys3.backspace_count == typed_chars_before_finish, (
            keys3.backspace_count,
            typed_chars_before_finish,
        )
        assert injector3.injected == ["Hallo Welt."], injector3.injected

        # calls after finish() are ignored (no further typing/backspacing)
        typer3.update("hallo welt extra")
        assert backend3.typed_text == "hallo welt", backend3.typed_text
        typer3.finish("should not happen", injector3)
        assert injector3.injected == ["Hallo Welt."], injector3.injected

        # -- finish() with empty final_text: only backspaces, no inject -----
        backend4 = _FakeTypeBackend()
        keys4 = _FakeKeyController()
        typer4 = LiveTyper(type_text=backend4, keyboard_controller=keys4)
        typer4.update("verworfen")
        typer4.update("verworfen")  # repeat: confirms "verworfen" as committed
        typed_chars4 = typer4.typed_chars
        assert typed_chars4 > 0, typed_chars4

        injector4 = _FakeInjector()
        typer4.finish("", injector4)
        assert keys4.backspace_count == typed_chars4, (keys4.backspace_count, typed_chars4)
        assert injector4.injected == [], injector4.injected

        # -- finish() with typed_chars == 0: direct inject, no backspaces ---
        backend5 = _FakeTypeBackend()
        keys5 = _FakeKeyController()
        typer5 = LiveTyper(type_text=backend5, keyboard_controller=keys5)
        injector5 = _FakeInjector()
        typer5.finish("Nothing was typed live.", injector5)
        assert keys5.backspace_count == 0, keys5.backspace_count
        assert injector5.injected == ["Nothing was typed live."], injector5.injected

        # -- replace_on_final=False: leaves live-typed text standing --------
        backend6 = _FakeTypeBackend()
        keys6 = _FakeKeyController()
        typer6 = LiveTyper(type_text=backend6, keyboard_controller=keys6, replace_on_final=False)
        typer6.update("bleibt stehen")
        typer6.update("bleibt stehen")  # repeat: confirms both words as committed
        typed_chars6 = typer6.typed_chars
        assert typed_chars6 > 0, typed_chars6

        injector6 = _FakeInjector()
        typer6.finish("Bleibt stehen.", injector6)
        assert keys6.backspace_count == 0, keys6.backspace_count
        assert injector6.injected == [], injector6.injected

        # -- reset() clears state for a new recording (same instance) -------
        typer6.reset()
        assert typer6.typed_chars == 0, typer6.typed_chars
        calls_before_reset = len(backend6.calls)
        typer6.update("neu")
        assert len(backend6.calls) == calls_before_reset, "nothing should type on the first update after reset"
        typer6.update("neu satz")
        assert backend6.calls[-1] == "neu", f"expected 'neu' committed after reset, got {backend6.calls[-1]!r}"

        # -- config parsing: livePreview.mode / replaceOnFinal ----------------
        from src import config as config_module

        missing_config = Path(tempfile.gettempdir()) / "pushscribe_selftest_missing_config.json"
        if missing_config.exists():
            missing_config.unlink()
        default_cfg = config_module.load_config(path=missing_config)
        assert default_cfg["livePreview"]["mode"] == "type", default_cfg["livePreview"]["mode"]
        assert default_cfg["livePreview"]["replaceOnFinal"] is True

        merged = config_module._deep_merge(
            config_module.DEFAULT_CONFIG, {"livePreview": {"mode": "overlay", "replaceOnFinal": False}}
        )
        assert merged["livePreview"]["mode"] == "overlay", merged["livePreview"]["mode"]
        assert merged["livePreview"]["replaceOnFinal"] is False
        # unrelated defaults must survive the merge untouched
        assert merged["livePreview"]["model"] == "small"
        assert merged["hotkey"] == config_module.DEFAULT_CONFIG["hotkey"]
    except Exception as exc:
        _fail(f"LiveTyper: {exc!r}")
        return False

    _ok("LiveTyper (LocalAgreement-2 commit logic, finish()/reset(), livePreview.mode config)")
    return True


def check_injector_roundtrip() -> bool:
    try:
        from src.injector import read_clipboard_text, write_clipboard_text

        previous = read_clipboard_text()
        probe_text = "pushscribe-selftest-probe-12345"
        write_clipboard_text(probe_text)
        readback = read_clipboard_text()
        assert readback == probe_text, f"clipboard readback mismatch: {readback!r}"

        if previous is not None:
            write_clipboard_text(previous)
            restored = read_clipboard_text()
            assert restored == previous, "clipboard restore mismatch"
    except Exception as exc:
        _fail(f"Injector clipboard roundtrip: {exc!r}")
        return False

    _ok("Injector clipboard roundtrip (set + restore, no Ctrl+V sent)")
    return True


def check_phase_one() -> bool:
    """Backend contract checks using temporary files and simulated events."""
    try:
        # A fresh process ensures earlier model tests cannot hide an eager import.
        result = subprocess.run(
            [sys.executable, "-B", "-c",
             "import sys; import src.app; assert 'faster_whisper' not in sys.modules"],
            cwd=PROJECT_ROOT, capture_output=True, text=True, timeout=30,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        _ok("src.app import does not import faster_whisper")

        from src import config, history, i18n, storage
        from src.hotkey import HotkeyListener, _WM_KEYDOWN, _WM_KEYUP
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory(prefix="pushscribe-phase1-") as directory:
            config_path = Path(directory) / "config.json"
            history_path = Path(directory) / "history.json"
            with patch.object(config, "CONFIG_PATH", config_path), patch.object(history, "HISTORY_PATH", history_path):
                defaults = config.load_config()
                assert defaults["hotkeyMode"] == "hold"
                assert defaults["uiLanguage"] == "en"
                assert defaults["autostart"] is False
                assert defaults["history"] == {"enabled": True, "maxEntries": 50}
                assert defaults["setupComplete"] is False
                config.save_config_partial({"hotkey": "f8"})
                assert config.load_config()["setupComplete"] is False

                storage.write_json_atomic(config_path, {"audio": {"device": 7}, "custom": "keep"})
                assert config.load_config()["setupComplete"] is True
                with patch.object(storage.os, "replace", wraps=storage.os.replace) as replace:
                    config.save_config_partial({"audio": {"preRollMs": 800}})
                    assert replace.call_count == 1
                    source, destination = replace.call_args.args
                    assert source.parent == destination.parent and source != destination
                saved = json.loads(config_path.read_text(encoding="utf-8"))
                assert saved["audio"] == {"device": 7, "preRollMs": 800}
                assert saved["custom"] == "keep" and saved["setupComplete"] is True
                before = config_path.read_bytes()
                with patch.object(storage.os, "replace", side_effect=OSError("simulated replace failure")), \
                        patch.object(config.logger, "exception"):
                    try:
                        config.save_config_partial({"custom": "lost"})
                        raise AssertionError("Expected save failure")
                    except OSError:
                        pass
                assert config_path.read_bytes() == before
                assert not list(Path(directory).glob("*.tmp"))
                config.save_config_partial({"hotkeyMode": "bad", "uiLanguage": "bad", "setupComplete": False})
                with patch.object(config.logger, "warning") as warning:
                    invalid = config.load_config()
                    assert warning.call_count == 2
                assert invalid["hotkeyMode"] == "hold" and invalid["uiLanguage"] == "en"
                assert invalid["setupComplete"] is False
                _ok("Phase 1 config defaults, migration, validation and atomic partial merge")

                cfg = {"history": {"enabled": True, "maxEntries": 2}}
                for text in ("one", "two", "three"):
                    history.append_entry(text, 1234, cfg)
                entries = history.load_history()
                assert [entry["text"] for entry in entries] == ["three", "two"]
                assert entries[0]["durationMs"] == 1234 and entries[0]["ts"]
                history.append_entry(" ", 1, cfg)
                cfg["history"]["enabled"] = False
                history.append_entry("disabled", 1, cfg)
                assert history.load_history() == entries
                history.clear_history()
                assert history.load_history() == []
                _ok("History newest-first ordering, cap, disabled/empty skips and clear")

        assert set(i18n.STRINGS["en"]) == set(i18n.STRINGS["de"]) == set(i18n.STRINGS["es"]) == set(i18n.STRINGS["fr"])
        with patch.object(i18n, "_missing", set()), patch.object(i18n.logger, "warning") as warning:
            assert i18n.t("enabled", "unknown") == "Enabled"
            assert i18n.t("enabled", "unknown") == "Enabled"
            assert warning.call_count == 1
        _ok("i18n English/German key parity and log-once English fallback")

        for hotkey in ("f9", "mouse:x2"):
            events = []
            listener = HotkeyListener(hotkey, lambda: events.append("start"),
                                      lambda: events.append("stop"), mode="toggle")
            listener._dispatch = lambda callback: callback()
            listener._handle_press()
            listener._handle_press()
            listener._handle_press()
            assert events == ["start"]
            listener._handle_release()
            assert events == ["start"]
            listener._handle_press()
            listener._handle_press()
            listener._handle_release()
            assert events == ["start", "stop"]
            listener._handle_press()
            listener._handle_release()
            assert events == ["start", "stop", "start"]

        events = []
        listener = HotkeyListener("f9", lambda: events.append("start"), lambda: events.append("stop"))
        listener._dispatch = lambda callback: callback()
        with patch("src.hotkey.threading.Timer"):
            listener._handle_press()
            listener._handle_release()
            assert events == []  # short hold is still debounced
            listener._handle_press()
            listener._fire_start()
            listener._handle_release()
            assert events == ["start", "stop"]
        listener._keyboard_listener = Mock()
        listener._win32_event_filter(_WM_KEYDOWN, SimpleNamespace(vkCode=listener._target_vk + 1))
        listener._keyboard_listener.suppress_event.assert_not_called()
        listener._win32_event_filter(_WM_KEYUP, SimpleNamespace(vkCode=listener._target_vk))
        listener._keyboard_listener.suppress_event.assert_called_once()
        _ok("Hold/toggle state machine, auto-repeat rejection and configured-key-only suppression")

        from src import autostart
        with patch.object(autostart, "winreg") as registry:
            key = registry.CreateKeyEx.return_value.__enter__.return_value
            autostart.set_autostart(True)
            expected = (f'"{(autostart.PROJECT_ROOT / ".venv/Scripts/pythonw.exe").as_posix()}" '
                        f'"{(autostart.PROJECT_ROOT / "pushscribe.pyw").as_posix()}"')
            registry.SetValueEx.assert_called_once_with(key, "PushScribe", 0, registry.REG_SZ, expected)
            autostart.set_autostart(False)
            assert registry.DeleteValue.call_args_list == [
                ((key, autostart.LEGACY_VALUE_NAME),),
                ((key, autostart.LEGACY_VALUE_NAME),),
                ((key, "PushScribe"),),
            ]
            registry.DeleteValue.side_effect = FileNotFoundError
            autostart.set_autostart(False)
            registry.SetValueEx.reset_mock()
            autostart.set_autostart(True)
            registry.SetValueEx.assert_called_once_with(key, "PushScribe", 0, registry.REG_SZ, expected)
            registry.QueryValueEx.return_value = (expected, registry.REG_SZ)
            assert autostart.is_autostart_enabled()
            registry.OpenKey.side_effect = FileNotFoundError
            assert not autostart.is_autostart_enabled()
        _ok("Autostart quoted launcher command, enable/delete and registry read (mocked)")
    except Exception as exc:
        _fail(f"Phase 1 backend: {exc!r}")
        return False
    return True


def check_loading_pipeline() -> bool:
    """Exercise loading/recording/status and injection without hooks or hardware."""
    try:
        import src.app as app_module
        from src import config

        with tempfile.TemporaryDirectory(prefix="pushscribe-status-") as directory, \
                patch.object(app_module, "PROJECT_ROOT", Path(directory)), \
                patch.object(config, "load_config", return_value=config._deep_merge(config.DEFAULT_CONFIG, {})), \
                patch.object(app_module, "Recorder"), patch.object(app_module, "Cleaner"), \
                patch.object(app_module, "Injector"), patch.object(app_module, "Transcriber"), \
                patch.object(app_module, "LivePreview"), patch.object(app_module, "LiveTyper"), \
                patch.object(app_module, "RecordingOverlay"), patch.object(app_module, "TrayUI"):
            app = app_module.PushScribeApp()
            status_path = Path(directory) / "status.json"

            def status():
                return json.loads(status_path.read_text(encoding="utf-8"))

            app._publish_state()
            assert status()["state"] == "loading" and status()["device"] is None
            app._on_hotkey_start()
            assert status()["state"] == "recording"
            app._recorder.start.assert_called_once()
            app._preview.start.assert_not_called()
            assert not app._typer_active_for_recording
            app._transcriber.active_device = "cpu"
            app._load_models()
            assert status()["state"] == "recording"  # loading must not reset an active recording
            assert status()["modelsReady"] and status()["previewReady"]
            app._preview.start.assert_not_called()  # no mid-recording preview activation
            app._recorder.stop.return_value = np.zeros(16000, dtype=np.float32)
            app._transcriber.transcribe.return_value = "raw"
            app._cleaner.clean.return_value = "Final text."
            app._injector.inject.return_value = True
            with patch.object(app_module, "append_entry") as append:
                app.models_ready.clear()

                def become_ready(timeout):
                    app._recorder.stop.assert_called_once()
                    app._transcriber.transcribe.assert_not_called()
                    app.models_ready.set()
                    return True

                with patch.object(app.models_ready, "wait", side_effect=become_ready) as wait:
                    app._process_recording()
                    wait.assert_called_once()
                append.assert_called_once_with("Final text.", 1000, app._config)
                append.reset_mock()
                app._injector.inject.return_value = False
                app._safe_inject("failed")
                append.assert_not_called()
            assert status()["state"] == "idle"
            app._on_toggle_enabled(False)
            assert status()["state"] == "disabled"
            app._on_quit()
            assert status()["state"] == "stopped"

            failed = app_module.PushScribeApp()
            failed._recorder.reset_mock()
            failed._ui.reset_mock()
            failed._transcriber.load.side_effect = RuntimeError("test load failure")
            with patch.object(app_module.logger, "exception"):
                failed._load_models()
            assert status()["state"] == "error" and not failed.models_ready.is_set()
            failed._on_hotkey_start()
            failed._recorder.start.assert_not_called()
            failed._ui.beep_error.assert_called_once()
            with patch.object(app_module.logger, "error"):
                assert not failed._wait_for_models()
                failed._model_failed.clear()
                with patch.object(app_module.time, "monotonic", side_effect=[0, 301]):
                    assert not failed._wait_for_models()
        _ok("Loading pipeline, preview gating, status transitions, history success gate and timeout/failure")
    except Exception as exc:
        _fail(f"Loading pipeline: {exc!r}")
        return False
    return True


def main() -> int:
    print("PushScribe selftest")
    print("=" * 60)

    from scripts.test_phase2 import run_checks as check_phase_two

    results = [
        check_phase_two(),
        check_phase_one(),
        check_loading_pipeline(),
        check_transcription(),
        check_config_parsing(),
        check_audio_device_config(),
        check_settings_module(),
        check_settings_write_config(),
        check_overlay_module(),
        check_cleanup_fallback(),
        check_cleanup_key_lookup(),
        check_cleanup_rules_backend(),
        check_recorder_snapshot(),
        check_recorder_ring_buffer(),
        check_preview_module(),
        check_preview_transcription(),
        check_live_typer(),
        check_injector_roundtrip(),
    ]

    print("=" * 60)
    if all(results):
        print("ALL CHECKS PASSED")
        return 0
    print("SOME CHECKS FAILED")
    return 1


if __name__ == "__main__":
    sys.exit(main())
