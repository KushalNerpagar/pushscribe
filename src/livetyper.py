"""Wispr-Flow-style live typing: types stable words of an in-progress live
preview transcript directly into whatever field currently has focus, as they
are recognized — instead of (or in addition to) showing them in the overlay
caption pill (see ``overlay.py`` / ``preview.py``).

Whisper continuously revises the tail of its running hypothesis as more
audio arrives, so the raw hypothesis string is never safe to type as-is: a
naive "type whatever changed" approach would produce visible flicker
(backspacing and retyping words while the user is still speaking). Instead
this module implements **LocalAgreement-2**: a word is only considered
"committed" (safe to type, and never revised again) once it appears as an
identical prefix word in two *consecutive* hypotheses. Because committed
words are stable, typing is purely append-only while a recording is in
progress — no backspacing happens until :meth:`LiveTyper.finish`.

Design constraints this class must uphold:

- Never break the dictation cycle: every public method catches and logs all
  exceptions internally.
- Thread-safe: :meth:`update` is called from the ``LivePreview`` worker
  thread (see ``preview.py``) while :meth:`finish`/:meth:`reset` are called
  from the app's processing/hotkey threads.
- Testable without sending real keystrokes: both the text-typing backend and
  the finish-time backspacing go through injectable callables/objects so
  ``scripts/selftest.py`` can verify behavior with fakes.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable, List, Optional, Protocol

from pynput.keyboard import Controller, Key

logger = logging.getLogger(__name__)

# How many backspace key events to send before pausing briefly, so slow
# applications (e.g. web-based editors) can keep up without dropping events.
_BACKSPACE_BATCH_SIZE = 50
_BACKSPACE_BATCH_PAUSE_SECONDS = 0.01


class _KeyController(Protocol):
    def press(self, key: object) -> None: ...
    def release(self, key: object) -> None: ...


def _common_prefix_len(previous_words: List[str], current_words: List[str]) -> int:
    """Returns the length of the longest common prefix between two word
    lists, comparing case-sensitively word by word.
    """
    count = 0
    for previous_word, current_word in zip(previous_words, current_words):
        if previous_word != current_word:
            break
        count += 1
    return count


class LiveTyper:
    """Incrementally types the stable (LocalAgreement-2 committed) prefix of
    a growing live-transcription hypothesis into the focused field.

    One instance is meant to live for the app's whole lifetime and be
    driven through repeated :meth:`reset` -> :meth:`update` (many) ->
    :meth:`finish` cycles, one per recording.
    """

    def __init__(
        self,
        type_text: Optional[Callable[[str], None]] = None,
        replace_on_final: bool = True,
        keyboard_controller: Optional[_KeyController] = None,
    ) -> None:
        """
        Args:
            type_text: Callable that types a string into the focused field.
                Defaults to a real ``pynput`` keyboard controller's
                ``.type()``. Injectable so tests never send real keystrokes.
            replace_on_final: If ``True`` (default), :meth:`finish` erases
                the live-typed preview text and replaces it with the more
                accurate final transcript. If ``False``, the live-typed text
                is left standing as-is once a recording completes (a
                deliberate user choice — see the README).
            keyboard_controller: Object with ``press``/``release`` used to
                send backspace key events during :meth:`finish`. Defaults to
                a real ``pynput`` keyboard controller. Injectable so tests
                never send real key events.
        """
        self._type_text = type_text or Controller().type
        self._replace_on_final = replace_on_final
        self._keyboard_controller = keyboard_controller or Controller()

        self._lock = threading.Lock()
        self._prev_words: List[str] = []
        self._typed_word_count = 0
        self._typed_chars = 0
        self._finished = False

    @property
    def typed_chars(self) -> int:
        with self._lock:
            return self._typed_chars

    # -- per-recording lifecycle --------------------------------------------

    def reset(self) -> None:
        """Clears all state. Must be called once at the start of every
        recording, before the first :meth:`update` call.
        """
        try:
            with self._lock:
                self._prev_words = []
                self._typed_word_count = 0
                self._typed_chars = 0
                self._finished = False
        except Exception:
            logger.exception("LiveTyper.reset failed")

    def update(self, hypothesis: str) -> None:
        """Feeds the latest full live-preview hypothesis. Types any newly
        committed words (the longest common word-prefix between this
        hypothesis and the previous one, never shorter than what has
        already been typed) as a single append. No-op after
        :meth:`finish`/before the next :meth:`reset`.
        """
        if hypothesis is None:
            return
        try:
            with self._lock:
                if self._finished:
                    return

                current_words = hypothesis.split()
                common_len = _common_prefix_len(self._prev_words, current_words)
                committed_len = max(common_len, self._typed_word_count)

                text_to_type = ""
                if committed_len > self._typed_word_count:
                    new_words = current_words[self._typed_word_count : committed_len]
                    prefix = " " if self._typed_word_count > 0 else ""
                    text_to_type = prefix + " ".join(new_words)

                self._prev_words = current_words
                if text_to_type:
                    self._typed_word_count = committed_len
                    self._typed_chars += len(text_to_type)

            if text_to_type:
                self._type_text(text_to_type)
        except Exception:
            logger.exception("LiveTyper.update failed")

    def finish(self, final_text: str, injector) -> bool:
        """Ends the live-typing cycle for the current recording.

        - No text was committed live (``typed_chars == 0``): pastes
          ``final_text`` the normal way (``injector.inject``).
        - ``final_text`` is empty/None (the recording was discarded): only
          erases whatever was typed live, no paste — a stale preview must
          never be left standing.
        - Otherwise, if ``replace_on_final`` is ``True`` (default): erases
          the live-typed text via backspaces, then pastes ``final_text``.
        - Otherwise (``replace_on_final`` is ``False``): does nothing
          further — the live-typed text is left standing as the result.

        Safe to call at most once per :meth:`reset` cycle; later calls
        before the next :meth:`reset` are ignored. Never raises. Returns True
        only when the final text was successfully injected.
        """
        try:
            with self._lock:
                if self._finished:
                    return False
                self._finished = True
                typed_chars = self._typed_chars
                replace_on_final = self._replace_on_final

            if not final_text:
                if typed_chars > 0:
                    self._send_backspaces(typed_chars)
                return False

            if typed_chars == 0:
                return bool(injector.inject(final_text))

            if not replace_on_final:
                return False

            self._send_backspaces(typed_chars)
            return bool(injector.inject(final_text))
        except Exception:
            logger.exception("LiveTyper.finish failed")
            return False

    # -- key event helpers ---------------------------------------------------

    def _send_backspaces(self, count: int) -> None:
        for i in range(count):
            self._keyboard_controller.press(Key.backspace)
            self._keyboard_controller.release(Key.backspace)
            if (i + 1) % _BACKSPACE_BATCH_SIZE == 0:
                time.sleep(_BACKSPACE_BATCH_PAUSE_SECONDS)
