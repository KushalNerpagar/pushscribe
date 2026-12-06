"""Small always-on-top recording indicator overlay.

A borderless, click-through window pinned to the bottom-right corner of the
screen: hidden while idle, a red pulsing microphone icon while recording,
orange while processing — so the user has instant visual confirmation the
hotkey press was registered without needing to glance at the tray icon.

While recording, a live-transcription caption ("pill") can appear to the
left of the mic icon, showing the last ~2 lines of the in-progress preview
transcript (see ``preview.py``). The pill is purely cosmetic — the mic
icon's on-screen anchor point never moves; the window grows to the left
(and vertically, symmetrically around the mic icon) to make room for the
pill, then shrinks back down when the text is cleared.

Tkinter is single-threaded and pystray already owns the process's main
thread (see ``ui.py``/``app.py``), so this window runs its own dedicated
thread with its own ``Tk()`` instance and mainloop. All communication into
that thread happens exclusively through a thread-safe ``queue.Queue`` that
the Tk thread drains via a ``root.after(...)`` poll loop — nothing outside
that thread may ever touch a Tk widget directly.

The overlay is pure comfort, never load-bearing: every method is wrapped so
a failure here (Tkinter unavailable, ``winfo_id`` weirdness, a click-through
Win32 call failing, ...) is logged and swallowed, never raised into the
caller's dictation cycle. If the thread fails to initialize at all, every
public method becomes a silent no-op.
"""
from __future__ import annotations

import logging
import queue
import threading
import tkinter as tk
import tkinter.font as tkfont
from typing import Optional

logger = logging.getLogger(__name__)

_WINDOW_SIZE = 36
_MARGIN_RIGHT = 24
_MARGIN_BOTTOM = 80  # clears the Windows taskbar (~48px) with room to spare
_TRANSPARENT_KEY = "#010203"  # arbitrary color unlikely to appear elsewhere
_POLL_INTERVAL_MS = 50
_PULSE_INTERVAL_MS = 80

# The whole window (mic icon + pill) is drawn at less than full opacity so
# the caption pill reads as "halbtransparent dunkel" against any background.
# Tkinter has no per-shape alpha on Windows without much heavier native
# layered-window code, so a uniform window alpha is the pragmatic choice;
# it combines fine with -transparentcolor (both are implemented via the
# same WS_EX_LAYERED window style) and is barely noticeable on the mic icon.
_WINDOW_ALPHA = 0.92

# Also doubles as the mic capsule fill color per state — recording = signal
# red, processing = orange, matching the app icon (see scripts/make_icon.py).
_STATE_COLORS: dict[str, str] = {
    "recording": "#E8280B",
    "processing": "#F0961E",
}

# -- mic icon geometry (style-matched to scripts/make_icon.py) --------------
# Bügel/Stiel/Standfuß are always paper-white regardless of state; only the
# capsule changes color. Must never equal _TRANSPARENT_KEY (checked below)
# or it would punch a hole through the icon instead of drawing it.
_MIC_ACCENT_COLOR = "#F0EDE8"

_MIC_CAPSULE_W = 11.0
_MIC_CAPSULE_RADIUS = 5.5
_MIC_ARC_W = 20.0
_MIC_ARC_H = 12.0
_MIC_ARC_STROKE = 2.5
_MIC_STEM_W = 3.0
_MIC_STEM_H = 6.0
_MIC_FOOT_W = 13.0
_MIC_FOOT_H = 2.5
# The capsule's bottom edge is fixed relative to the icon's anchor point so
# the bracket/stem/foot never shift; only the capsule's top edge moves for
# the pulse, giving a "breathing" capsule instead of a static one.
_MIC_CAPSULE_BOTTOM_OFFSET = -1.0

# Capsule height oscillates between these two values (pixels) while visible,
# the mic-icon equivalent of the old pulsing-dot radius animation.
_MIC_CAPSULE_H_MIN = 12.0
_MIC_CAPSULE_H_MAX = 16.0
_MIC_PULSE_STEP = 0.6


def _draw_mic_icon(canvas: "tk.Canvas", cx: float, cy: float, capsule_h: float, capsule_color: str) -> None:
    """Draws the mic pictogram — rounded capsule + U-shaped bracket + stem +
    foot — centered on the anchor point ``(cx, cy)``, in the same visual
    style as the app icon (see ``scripts/make_icon.py``). ``capsule_h`` is
    the current (pulsing) capsule height in pixels; ``capsule_color``
    reflects the current state (red while recording, orange while
    processing).
    """
    capsule_bottom = cy + _MIC_CAPSULE_BOTTOM_OFFSET
    capsule_top = capsule_bottom - capsule_h
    _draw_rounded_rect(
        canvas,
        cx - _MIC_CAPSULE_W / 2, capsule_top, cx + _MIC_CAPSULE_W / 2, capsule_bottom,
        _MIC_CAPSULE_RADIUS,
        fill=capsule_color, outline="",
    )

    arc_top = capsule_bottom - 4
    arc_bottom = arc_top + _MIC_ARC_H
    # start=180, extent=180 sweeps counter-clockwise from 9 o'clock through
    # 6 o'clock (bottom) to 3 o'clock, i.e. the bottom-half "cup" that
    # cradles the capsule from below with the opening facing up.
    canvas.create_arc(
        cx - _MIC_ARC_W / 2, arc_top, cx + _MIC_ARC_W / 2, arc_bottom,
        start=180, extent=180, style="arc",
        outline=_MIC_ACCENT_COLOR, width=_MIC_ARC_STROKE,
    )

    stem_top = arc_bottom - 1
    stem_bottom = stem_top + _MIC_STEM_H
    canvas.create_rectangle(
        cx - _MIC_STEM_W / 2, stem_top, cx + _MIC_STEM_W / 2, stem_bottom,
        fill=_MIC_ACCENT_COLOR, outline="",
    )

    foot_top = stem_bottom
    foot_bottom = foot_top + _MIC_FOOT_H
    canvas.create_rectangle(
        cx - _MIC_FOOT_W / 2, foot_top, cx + _MIC_FOOT_W / 2, foot_bottom,
        fill=_MIC_ACCENT_COLOR, outline="",
    )

# -- caption pill geometry --------------------------------------------------
_PILL_FONT_FAMILY = "Segoe UI"
_PILL_FONT_SIZE = 11
_PILL_MAX_WIDTH = 460  # total pill width cap, including padding
_PILL_PADDING_X = 14
_PILL_PADDING_Y = 10
_PILL_GAP = 10  # gap between the pill's right edge and the mic icon's left edge
_PILL_LINE_SPACING = 4
_PILL_MAX_LINES = 2
_PILL_TEXT_MAX_WIDTH = _PILL_MAX_WIDTH - 2 * _PILL_PADDING_X
_PILL_BG = "#202024"
_PILL_FG = "#FFFFFF"
_PILL_RADIUS = 14


def _wrap_pill_text(text: str, font: "tkfont.Font", max_width: int) -> list[str]:
    """Greedy word-wraps ``text`` into lines that fit within ``max_width``
    pixels for ``font``. A single word longer than ``max_width`` is kept on
    its own line unbroken (no mid-word splitting).
    """
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if not current or font.measure(candidate) <= max_width:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def _pill_lines_for_display(
    text: str, font: "tkfont.Font", max_width: int, max_lines: int
) -> list[str]:
    """Wraps ``text`` and keeps only the last ``max_lines`` lines. If
    earlier lines were cut off, prefixes a leading "…" onto the first kept
    line (hard-trimming characters if that still overflows ``max_width``).
    """
    text = (text or "").strip()
    if not text:
        return []
    lines = _wrap_pill_text(text, font, max_width)
    if len(lines) <= max_lines:
        return lines
    kept = lines[-max_lines:]
    kept[0] = f"…{kept[0]}"
    while len(kept[0]) > 1 and font.measure(kept[0]) > max_width:
        kept[0] = "…" + kept[0][2:]
    return kept


def _pill_metrics(lines: list[str], font: "tkfont.Font") -> tuple[int, int]:
    """Returns the (width, height) in pixels the pill needs to draw
    ``lines``, including padding. ``(0, 0)`` for no lines.
    """
    if not lines:
        return 0, 0
    text_width = max(font.measure(line) for line in lines)
    line_height = font.metrics("linespace")
    text_height = line_height * len(lines) + _PILL_LINE_SPACING * (len(lines) - 1)
    width = min(text_width, _PILL_TEXT_MAX_WIDTH) + _PILL_PADDING_X * 2
    height = text_height + _PILL_PADDING_Y * 2
    return width, height


def _draw_rounded_rect(canvas: "tk.Canvas", x0: float, y0: float, x1: float, y1: float, radius: float, **kwargs):
    radius = max(0.0, min(radius, (x1 - x0) / 2, (y1 - y0) / 2))
    points = [
        x0 + radius, y0,
        x1 - radius, y0,
        x1, y0,
        x1, y0 + radius,
        x1, y1 - radius,
        x1, y1,
        x1 - radius, y1,
        x0 + radius, y1,
        x0, y1,
        x0, y1 - radius,
        x0, y0 + radius,
        x0, y0,
    ]
    return canvas.create_polygon(points, smooth=True, **kwargs)


class RecordingOverlay:
    """Thread-owning wrapper around a tiny Tkinter indicator window.

    Safe to construct even when no display/Tk backend is fully functional:
    construction spins up the thread and waits briefly for it to either
    report ready or fail, and every subsequent public call degrades to a
    no-op if the thread never became ready.
    """

    def __init__(self) -> None:
        self._queue: "queue.Queue[tuple[str, object]]" = queue.Queue()
        self._ready_event = threading.Event()
        self._available = False
        self._thread = threading.Thread(target=self._run, name="pushscribe-overlay", daemon=True)
        self._thread.start()

        # Give Tk a moment to initialize (or fail) before callers start
        # sending state updates; if it takes longer than this, later calls
        # simply queue up and get drained once/if the loop comes up.
        self._ready_event.wait(timeout=3.0)

    # -- public, thread-safe API ---------------------------------------------

    def set_state(self, state: str) -> None:
        """Queues a state change: ``"idle"``, ``"recording"``, or
        ``"processing"``. Unknown states are treated as ``"idle"``. Never
        raises.
        """
        if not self._available:
            return
        try:
            self._queue.put_nowait(("state", state))
        except Exception:
            logger.debug("Failed to queue overlay state %r", state, exc_info=True)

    def set_preview_text(self, text: str) -> None:
        """Queues an update to the live-preview caption pill text. Only
        rendered while the overlay is in the ``"recording"`` state; ignored
        otherwise. Never raises.
        """
        if not self._available:
            return
        try:
            self._queue.put_nowait(("preview_text", text))
        except Exception:
            logger.debug("Failed to queue overlay preview text", exc_info=True)

    def stop(self) -> None:
        """Requests a clean shutdown of the overlay thread. Never raises;
        safe to call multiple times or when the overlay never came up.
        """
        if not self._available:
            return
        try:
            self._queue.put_nowait(("stop", None))
        except Exception:
            logger.debug("Failed to queue overlay stop", exc_info=True)

    # -- Tk-thread internals: everything below runs only on self._thread ----

    def _run(self) -> None:
        try:
            root = tk.Tk()
            root.overrideredirect(True)
            root.attributes("-topmost", True)
            root.attributes("-transparentcolor", _TRANSPARENT_KEY)
            root.attributes("-alpha", _WINDOW_ALPHA)
            root.configure(bg=_TRANSPARENT_KEY)

            screen_w = root.winfo_screenwidth()
            screen_h = root.winfo_screenheight()
            # Fixed reference point the mic icon is always anchored to,
            # regardless of whether the pill is shown: the mic icon's right
            # edge and vertical center never move.
            right_edge_x = screen_w - _MARGIN_RIGHT
            mic_center_y = screen_h - _MARGIN_BOTTOM - _WINDOW_SIZE / 2

            x = right_edge_x - _WINDOW_SIZE
            y = int(mic_center_y - _WINDOW_SIZE / 2)
            root.geometry(f"{_WINDOW_SIZE}x{_WINDOW_SIZE}+{x}+{y}")

            canvas = tk.Canvas(
                root,
                width=_WINDOW_SIZE,
                height=_WINDOW_SIZE,
                bg=_TRANSPARENT_KEY,
                highlightthickness=0,
            )
            canvas.pack()

            pill_font = tkfont.Font(family=_PILL_FONT_FAMILY, size=_PILL_FONT_SIZE)

            root.withdraw()  # start hidden (idle state)
        except Exception:
            logger.exception("RecordingOverlay: Tk initialization failed; overlay disabled")
            self._available = False
            self._ready_event.set()
            return

        self._available = True
        self._ready_event.set()

        state = {
            "current": "idle",
            "capsule_h": _MIC_CAPSULE_H_MIN,
            "growing": True,
            "click_through_done": False,
            "preview_text": "",
            "lines": [],
            "pill_w": 0,
            "pill_h": 0,
            "canvas_w": _WINDOW_SIZE,
            "canvas_h": _WINDOW_SIZE,
        }

        def _redraw(color: str) -> None:
            """Cheap redraw within the current (already-sized) canvas.
            Used by both the heavy reposition path and the frequent pulse
            tick — it never touches window geometry.
            """
            canvas.delete("all")
            canvas_w = state["canvas_w"]
            canvas_h = state["canvas_h"]
            lines = state["lines"]
            if lines:
                pill_w, pill_h = state["pill_w"], state["pill_h"]
                pill_right = canvas_w - _WINDOW_SIZE - _PILL_GAP
                pill_left = pill_right - pill_w
                pill_top = (canvas_h - pill_h) / 2
                pill_bottom = pill_top + pill_h
                _draw_rounded_rect(
                    canvas, pill_left, pill_top, pill_right, pill_bottom, _PILL_RADIUS,
                    fill=_PILL_BG, outline="",
                )
                line_height = pill_font.metrics("linespace")
                text_y = pill_top + _PILL_PADDING_Y
                for i, line in enumerate(lines):
                    canvas.create_text(
                        pill_left + _PILL_PADDING_X,
                        text_y + i * (line_height + _PILL_LINE_SPACING),
                        text=line,
                        fill=_PILL_FG,
                        font=pill_font,
                        anchor="nw",
                    )
            capsule_h = state["capsule_h"]
            mic_cx = canvas_w - _WINDOW_SIZE / 2
            mic_cy = canvas_h / 2
            _draw_mic_icon(canvas, mic_cx, mic_cy, capsule_h, color)

        def _reposition_and_redraw() -> None:
            """Recomputes pill wrapping/sizing, resizes+repositions the
            window (keeping the mic icon's anchor fixed), and redraws. Called on
            state changes and preview-text updates — not on every pulse
            tick, to avoid needless window-geometry churn.
            """
            color = _STATE_COLORS.get(state["current"])
            if color is None:
                root.withdraw()
                canvas.delete("all")
                return

            preview_text = state["preview_text"] if state["current"] in ("recording", "processing") else ""
            lines = (
                _pill_lines_for_display(preview_text, pill_font, _PILL_TEXT_MAX_WIDTH, _PILL_MAX_LINES)
                if preview_text
                else []
            )
            pill_w, pill_h = _pill_metrics(lines, pill_font)
            state["lines"] = lines
            state["pill_w"] = pill_w
            state["pill_h"] = pill_h

            canvas_w = _WINDOW_SIZE if not lines else _WINDOW_SIZE + _PILL_GAP + pill_w
            canvas_h = max(_WINDOW_SIZE, pill_h)
            state["canvas_w"] = canvas_w
            state["canvas_h"] = canvas_h

            win_x = right_edge_x - canvas_w
            win_y = int(mic_center_y - canvas_h / 2)

            canvas.config(width=canvas_w, height=canvas_h)
            root.geometry(f"{canvas_w}x{canvas_h}+{win_x}+{win_y}")
            _redraw(color)
            root.deiconify()
            if not state["click_through_done"]:
                _make_click_through()
                state["click_through_done"] = True

        def _apply_state(new_state: str) -> None:
            if new_state not in _STATE_COLORS:
                new_state = "idle"
            state["current"] = new_state
            if new_state != "processing":
                # "recording" starts a fresh caption; "idle" hides it.
                # "processing" deliberately keeps the last preview text on
                # screen while the final transcript/cleanup/paste runs.
                state["preview_text"] = ""
            try:
                _reposition_and_redraw()
            except Exception:
                logger.exception("RecordingOverlay: failed to apply state %r", new_state)

        def _apply_preview_text(text: str) -> None:
            if state["current"] != "recording":
                # Stray/late preview updates (e.g. after stop already fired)
                # must never resurrect or corrupt the pill.
                return
            state["preview_text"] = text or ""
            try:
                _reposition_and_redraw()
            except Exception:
                logger.exception("RecordingOverlay: failed to apply preview text")

        def _make_click_through() -> None:
            try:
                import win32con
                import win32gui

                hwnd = root.winfo_id()
                # winfo_id() on Tk returns the child window; the click-through
                # style must be applied to the actual top-level frame.
                parent = win32gui.GetParent(hwnd)
                target = parent if parent else hwnd
                style = win32gui.GetWindowLong(target, win32con.GWL_EXSTYLE)
                style |= win32con.WS_EX_LAYERED | win32con.WS_EX_TRANSPARENT | win32con.WS_EX_TOOLWINDOW
                win32gui.SetWindowLong(target, win32con.GWL_EXSTYLE, style)
            except Exception:
                logger.debug("RecordingOverlay: click-through setup failed (non-fatal)", exc_info=True)

        def _poll_queue() -> None:
            try:
                while True:
                    try:
                        kind, payload = self._queue.get_nowait()
                    except queue.Empty:
                        break
                    if kind == "stop":
                        root.destroy()
                        return
                    if kind == "state":
                        _apply_state(payload if isinstance(payload, str) else "idle")
                    elif kind == "preview_text":
                        _apply_preview_text(payload if isinstance(payload, str) else "")
            except Exception:
                logger.exception("RecordingOverlay: error processing queued command")
            try:
                root.after(_POLL_INTERVAL_MS, _poll_queue)
            except Exception:
                logger.debug("RecordingOverlay: failed to reschedule poll loop", exc_info=True)

        def _pulse() -> None:
            try:
                if state["current"] in _STATE_COLORS:
                    h = state["capsule_h"]
                    if state["growing"]:
                        h += _MIC_PULSE_STEP
                        if h >= _MIC_CAPSULE_H_MAX:
                            h = _MIC_CAPSULE_H_MAX
                            state["growing"] = False
                    else:
                        h -= _MIC_PULSE_STEP
                        if h <= _MIC_CAPSULE_H_MIN:
                            h = _MIC_CAPSULE_H_MIN
                            state["growing"] = True
                    state["capsule_h"] = h
                    _redraw(_STATE_COLORS[state["current"]])
            except Exception:
                logger.exception("RecordingOverlay: error during pulse animation")
            try:
                root.after(_PULSE_INTERVAL_MS, _pulse)
            except Exception:
                logger.debug("RecordingOverlay: failed to reschedule pulse loop", exc_info=True)

        try:
            root.after(_POLL_INTERVAL_MS, _poll_queue)
            root.after(_PULSE_INTERVAL_MS, _pulse)
            root.mainloop()
        except Exception:
            logger.exception("RecordingOverlay: mainloop crashed")
        finally:
            self._available = False
