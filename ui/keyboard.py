"""On-screen touchless QWERTY keyboard for GestureOS.

Can be controlled by:
- Pinch gestures from up to TWO hands simultaneously (each hand gets its own
  colored cursor dot on the keyboard and pinch latch).
- Normal mouse clicks (never steals keyboard focus from your active app thanks
  to WA_ShowWithoutActivating + Tool window flag + NoFocus buttons).

When a key is pressed, `type_requested` emits the character / special key name
which MainWindow sends to pyautogui so it types into the focused application.
"""

from __future__ import annotations

import time
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QGridLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

# Layout rows: (key_id, label, column_span). Each row spans 15 grid columns.
KEY_ROWS: List[List[Tuple[str, str, int]]] = [
    [
        ("1", "1", 1), ("2", "2", 1), ("3", "3", 1), ("4", "4", 1), ("5", "5", 1),
        ("6", "6", 1), ("7", "7", 1), ("8", "8", 1), ("9", "9", 1), ("0", "0", 1),
        ("-", "-", 1), ("=", "=", 1), ("BACKSPACE", "Backspace", 3),
    ],
    [
        ("TAB", "Tab", 2),
        ("q", "Q", 1), ("w", "W", 1), ("e", "E", 1), ("r", "R", 1), ("t", "T", 1),
        ("y", "Y", 1), ("u", "U", 1), ("i", "I", 1), ("o", "O", 1), ("p", "P", 1),
        ("[", "[", 1), ("]", "]", 1), ("\\", "\\", 1),
    ],
    [
        ("CAPS", "Caps", 2),
        ("a", "A", 1), ("s", "S", 1), ("d", "D", 1), ("f", "F", 1), ("g", "G", 1),
        ("h", "H", 1), ("j", "J", 1), ("k", "K", 1), ("l", "L", 1),
        (";", ";", 1), ("'", "'", 1), ("ENTER", "Enter", 2),
    ],
    [
        ("SHIFT", "Shift", 3),
        ("z", "Z", 1), ("x", "X", 1), ("c", "C", 1), ("v", "V", 1), ("b", "B", 1),
        ("n", "N", 1), ("m", "M", 1),
        (",", ",", 1), (".", ".", 1), ("/", "/", 1), ("HIDE", "Hide", 2),
    ],
    [
        ("SPACE", "Space", 11), ("ESC", "Esc", 2), ("CLEAR", "Clear", 2),
    ],
]

SHIFT_MAP = {
    "1": "!", "2": "@", "3": "#", "4": "$", "5": "%", "6": "^", "7": "&", "8": "*",
    "9": "(", "0": ")", "-": "_", "=": "+", "[": "{", "]": "}", "\\": "|", ";": ":",
    "'": '"', ",": "<", ".": ">", "/": "?",
}


class OnScreenKeyboard(QWidget):
    type_requested = Signal(str)
    hide_requested = Signal()
    visibility_changed = Signal(bool)

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("GestureOS Touchless Keyboard")
        # Frameless + stays-on-top Tool window: floats directly over the webcam feed with no
        # opaque title bar or background box, and never appears in Alt+Tab.
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        # Never steal focus from the app being typed into (also sets WS_EX_NOACTIVATE on Windows).
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        # Allow overlay to size itself to the webcam feed rectangle exactly.
        self.setMinimumSize(180, 100)
        self.resize(860, 400)

        self._shift = False
        self._caps = False
        self._buffer = ""
        self._buttons: Dict[str, QPushButton] = {}
        self._btn_states: Dict[str, str] = {}
        self._hover_keys: Dict[int, Optional[str]] = {0: None, 1: None}
        self._flash_until: Dict[str, float] = {}
        self._font_px = 13

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 4)
        layout.setSpacing(4)

        # Kept for compatibility but hidden so the overlay stays clean and minimal.
        self.info_label = QLabel("Pinch a key to type")
        self.info_label.hide()

        self.preview_label = QLabel("Typed: ...")
        self.preview_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.preview_label.setStyleSheet(
            "background: rgba(6, 18, 30, 72); border: 1px solid rgba(103, 232, 249, 110); border-radius: 5px; "
            "color: #ffffff; font-family: Consolas, monospace; font-size: 12px; font-weight: 600; padding: 1px 6px;"
        )
        self.preview_label.setMinimumHeight(18)
        self.preview_label.setMaximumHeight(24)
        layout.addWidget(self.preview_label)

        self.keys_host = QWidget(self)
        # WA_TranslucentBackground (NOT a 'background: transparent' stylesheet on this container,
        # which wipes child alpha in Qt's backing store) keeps the 40% key fills composited cleanly.
        self.keys_host.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        grid = QGridLayout(self.keys_host)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(4)
        grid.setVerticalSpacing(4)

        for r, row in enumerate(KEY_ROWS):
            col = 0
            for key_id, label, span in row:
                btn = QPushButton(label)
                btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
                btn.setProperty("keyId", key_id)
                btn.setProperty("vstate", "normal")
                btn.setMinimumHeight(16)
                btn.clicked.connect(lambda _checked=False, k=key_id: self.press_key(k))
                grid.addWidget(btn, r, col, 1, span)
                self._buttons[key_id] = btn
                self._btn_states[key_id] = "normal"
                col += span

        layout.addWidget(self.keys_host, 1)

        # Fingertip cursor rings sit right on the fingertip visible in the webcam feed below.
        self.dot1 = QLabel(self)
        self.dot1.setFixedSize(20, 20)
        self.dot1.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.dot1.setStyleSheet("background: rgba(34, 211, 238, 28); border: 2px solid #22d3ee; border-radius: 10px;")
        self.dot1.hide()

        self.dot2 = QLabel(self)
        self.dot2.setFixedSize(20, 20)
        self.dot2.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.dot2.setStyleSheet("background: rgba(244, 114, 182, 28); border: 2px solid #f472b6; border-radius: 10px;")
        self.dot2.hide()

        self._apply_styles()

    def _apply_styles(self) -> None:
        # Very light key tint (~18% opacity, alpha 46/255) so your fingers and pinch stay clearly
        # visible right through the keys. Letters stay 100% opaque white and key borders stay
        # crisp so you can tell exactly which key you are over. Hovered keys highlight mostly via
        # a bright border + very faint tint so the fingertip on them is never hidden.
        fs = self._font_px
        self.setStyleSheet(f"""
            QWidget {{ background: transparent; color: #ffffff; font-family: 'Segoe UI'; }}
            QPushButton {{
                background: rgba(8, 20, 34, 46); color: #ffffff;
                border: 1px solid rgba(125, 211, 252, 125); border-radius: 6px;
                font-size: {fs}px; font-weight: 700; padding: 1px;
            }}
            QPushButton[vstate="hover1"] {{ border: 2px solid #22d3ee; background: rgba(34, 211, 238, 42); color: #ffffff; }}
            QPushButton[vstate="hover2"] {{ border: 2px solid #f472b6; background: rgba(244, 114, 182, 42); color: #ffffff; }}
            QPushButton[vstate="hover_both"] {{ border: 2px solid #c4b5fd; background: rgba(196, 181, 253, 48); color: #ffffff; }}
            QPushButton[vstate="toggled"] {{ border: 2px solid #34d399; background: rgba(52, 211, 153, 48); color: #ffffff; }}
            QPushButton[vstate="hover1_toggle"] {{ border: 2px solid #22d3ee; background: rgba(34, 211, 238, 48); color: #ffffff; }}
            QPushButton[vstate="flash"] {{ background: rgba(34, 211, 238, 120); color: #04121d; border: 2px solid #ffffff; }}
        """)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        # Keep letters crisp and proportional to key size as the overlay scales to the webcam feed.
        unit = self.width() / 15.0
        row_h = max(20.0, (self.height() - 36.0) / 6.0)
        fs = max(9, min(16, int(min(unit * 0.36, row_h * 0.34))))
        if fs != self._font_px:
            self._font_px = fs
            self._apply_styles()

    def position_bottom_center(self, geo: QRect) -> None:
        width = min(1120, max(760, int(geo.width() * 0.78)))
        height = 290
        self.resize(width, height)
        x = geo.x() + (geo.width() - width) // 2
        y = geo.y() + geo.height() - height - 14
        self.move(x, y)

    # ---- Hit testing for gestures ----

    def _button_rect_in_self(self, btn: QPushButton) -> QRect:
        top_left = btn.mapTo(self, QPoint(0, 0))
        return QRect(top_left, btn.size())

    def key_at_pixel(self, x: int, y: int) -> Optional[str]:
        # Accept a tiny out-of-bounds margin so edge keys are easier to hit.
        w = max(self.width(), 1)
        h = max(self.height(), 1)
        px = min(max(int(x), 0), w - 1)
        py = min(max(int(y), 0), h - 1)
        pt = QPoint(px, py)
        for key_id, btn in self._buttons.items():
            rect = self._button_rect_in_self(btn)
            # Small edge margin helps right/bottom keys like Backspace/Clear/Enter.
            hit_rect = rect.adjusted(-2, -2, 2, 2).intersected(QRect(0, 0, w, h))
            if hit_rect.contains(pt):
                return key_id
        return None

    def key_at_normalized(self, nx: float, ny: float) -> Optional[str]:
        if not (0.0 <= nx <= 1.0 and 0.0 <= ny <= 1.0):
            return None
        w = max(self.width(), 1)
        h = max(self.height(), 1)
        # Clamp to the valid pixel range so edge keys (right/bottom) are hittable at nx/ny == 1.0.
        x = min(int(nx * w), w - 1)
        y = min(int(ny * h), h - 1)
        return self.key_at_pixel(x, y)

    def button_center_normalized(self, key_id: str) -> Optional[Tuple[float, float]]:
        btn = self._buttons.get(key_id)
        if btn is None:
            return None
        rect = self._button_rect_in_self(btn)
        cx = rect.x() + rect.width() / 2.0
        cy = rect.y() + rect.height() / 2.0
        return (cx / max(self.width(), 1), cy / max(self.height(), 1))

    def _normalized_rect(self, key_id: str) -> Optional[Tuple[float, float, float, float]]:
        btn = self._buttons.get(key_id)
        if btn is None:
            return None
        r = self._button_rect_in_self(btn)
        w = max(self.width(), 1)
        h = max(self.height(), 1)
        return (r.x() / w, r.y() / h, r.width() / w, r.height() / h)

    def resolve_key_at(self, nx: float, ny: float, sticky_key: Optional[str] = None) -> Optional[str]:
        """Resolve normalized fingertip coordinates to a key with gap-bridging and hysteresis.

        - Exact hit on a key wins (subject to sticky retention near its edges).
        - Small gaps between adjacent keys snap to the nearest key so selection never drops out.
        - `sticky_key` (currently highlighted key) is retained against tiny boundary jitter,
          preventing accidental switches to neighboring letters.
        """
        # Clamp slightly out-of-range coords so edge keys (Backspace/Clear/Enter/right side)
        # remain reachable when the fingertip is at the camera/overlay edge.
        if nx < -0.03 or nx > 1.03 or ny < -0.03 or ny > 1.03:
            return None
        nx = min(max(float(nx), 0.0), 1.0)
        ny = min(max(float(ny), 0.0), 1.0)
        direct = self.key_at_normalized(nx, ny)

        if sticky_key in self._buttons:
            sr = self._normalized_rect(sticky_key)
            if sr is not None:
                sx, sy, sw, sh = sr
                pad_x, pad_y = sw * 0.12, sh * 0.12
                if (sx - pad_x <= nx <= sx + sw + pad_x) and (sy - pad_y <= ny <= sy + sh + pad_y):
                    if direct is None or direct == sticky_key:
                        return sticky_key
                    # Moved onto a neighbor key: switch only once inside its inner core.
                    dr = self._normalized_rect(direct)
                    if dr is not None:
                        dx, dy, dw, dh = dr
                        if (dx + 0.2 * dw <= nx <= dx + 0.8 * dw) and (dy + 0.2 * dh <= ny <= dy + 0.8 * dh):
                            return direct
                    return sticky_key

        if direct is not None:
            return direct

        # In a gap between keys: snap to nearest key within a small tolerance.
        w = max(self.width(), 1)
        h = max(self.height(), 1)
        px, py = nx * w, ny * h
        best_key: Optional[str] = None
        best_d = float("inf")
        for key_id, btn in self._buttons.items():
            r = self._button_rect_in_self(btn)
            dx = max(r.left() - px, 0.0, px - r.right())
            dy = max(r.top() - py, 0.0, py - r.bottom())
            d = (dx * dx + dy * dy) ** 0.5
            if d < best_d:
                best_d, best_key = d, key_id
        tolerance = max(8.0, min(w / 15.0, h / 6.0) * 0.45)
        return best_key if best_d <= tolerance else None

    # ---- Live hand pointers ----

    def update_pointers(self, pointers: List[Tuple[int, float, float, bool]]) -> None:
        """Update Hand 1 / Hand 2 fingertip markers and hovered key highlights.

        pointers: list of (slot, nx, ny, is_pinching) in overlay/webcam normalized coords.
        """
        dots = {0: self.dot1, 1: self.dot2}
        active_slots = set()

        for slot, nx, ny, pinching in pointers[:2]:
            if slot not in dots:
                continue
            active_slots.add(slot)
            x = max(0, min(self.width(), int(nx * self.width())))
            y = max(0, min(self.height(), int(ny * self.height())))
            dot = dots[slot]
            size = 24 if pinching else 20
            fill_rgb = "244, 114, 182" if slot == 1 else "34, 211, 238"
            stroke = "#f472b6" if slot == 1 else "#22d3ee"
            width_px = 3 if pinching else 2
            fill_alpha = 60 if pinching else 28
            if dot.width() != size or getattr(dot, "_pinching", None) != pinching:
                dot.setFixedSize(size, size)
                dot.setStyleSheet(
                    f"background: rgba({fill_rgb}, {fill_alpha}); border: {width_px}px solid {stroke}; "
                    f"border-radius: {size // 2}px;"
                )
                dot._pinching = pinching
            dot.move(x - size // 2, y - size // 2)
            dot.show()
            dot.raise_()
            self._hover_keys[slot] = self.resolve_key_at(nx, ny, sticky_key=self._hover_keys.get(slot))

        for slot, dot in dots.items():
            if slot not in active_slots:
                dot.hide()
                self._hover_keys[slot] = None

        self._refresh_button_states()

    def clear_pointers(self) -> None:
        self.dot1.hide()
        self.dot2.hide()
        self._hover_keys = {0: None, 1: None}
        self._refresh_button_states()

    def _refresh_button_states(self) -> None:
        h1 = self._hover_keys.get(0)
        h2 = self._hover_keys.get(1)
        for key_id, btn in self._buttons.items():
            is_toggle = (key_id == "SHIFT" and self._shift) or (key_id == "CAPS" and self._caps)
            if time.monotonic() < self._flash_until.get(key_id, 0.0):
                state = "flash"
            elif key_id == h1 and key_id == h2:
                state = "hover_both"
            elif key_id == h1:
                state = "hover1_toggle" if is_toggle else "hover1"
            elif key_id == h2:
                state = "hover2"
            elif is_toggle:
                state = "toggled"
            else:
                state = "normal"

            if self._btn_states.get(key_id) != state:
                self._btn_states[key_id] = state
                btn.setProperty("vstate", state)
                self.style().unpolish(btn)
                self.style().polish(btn)

    # ---- Key press handling ----

    def press_key(self, key_id: str) -> Optional[str]:
        """Handle a key press (from pinch or mouse click). Returns typed char if any."""
        typed_char: Optional[str] = None

        if key_id == "SHIFT":
            self._shift = not self._shift
            self._refresh_button_states()
            return None
        if key_id == "CAPS":
            self._caps = not self._caps
            self._shift = False
            self._refresh_button_states()
            return None
        if key_id == "HIDE":
            self.hide_requested.emit()
            return None
        if key_id == "CLEAR":
            self._buffer = ""
            self._update_preview()
            self._flash_button(key_id)
            return None
        if key_id == "BACKSPACE":
            self.type_requested.emit("BACKSPACE")
            self._buffer = self._buffer[:-1]
            self._update_preview()
            self._flash_button(key_id)
            return "BACKSPACE"
        if key_id == "ENTER":
            self.type_requested.emit("ENTER")
            self._buffer = (self._buffer + "\n")[-90:]
            self._update_preview()
            self._flash_button(key_id)
            return "ENTER"
        if key_id == "SPACE":
            self.type_requested.emit("SPACE")
            self._buffer = (self._buffer + " ") [-90:]
            self._update_preview()
            self._flash_button(key_id)
            return "SPACE"
        if key_id == "TAB":
            self.type_requested.emit("TAB")
            self._buffer = (self._buffer + "  ")[-90:]
            self._update_preview()
            self._flash_button(key_id)
            return "TAB"
        if key_id == "ESC":
            self.type_requested.emit("ESC")
            self._flash_button(key_id)
            return "ESC"

        # Regular printable key
        out = key_id
        if len(key_id) == 1:
            if key_id.isalpha():
                if self._shift or self._caps:
                    out = key_id.upper()
            elif self._shift and key_id in SHIFT_MAP:
                out = SHIFT_MAP[key_id]

        self.type_requested.emit(out)
        self._buffer = (self._buffer + out)[-90:]
        self._update_preview()
        typed_char = out

        if self._shift:
            self._shift = False
        self._refresh_button_states()
        self._flash_button(key_id)
        return typed_char

    def _flash_button(self, key_id: str) -> None:
        btn = self._buttons.get(key_id)
        if btn is None:
            return
        self._flash_until[key_id] = time.monotonic() + 0.14
        self._btn_states[key_id] = "flash"
        btn.setProperty("vstate", "flash")
        self.style().unpolish(btn)
        self.style().polish(btn)

        def restore() -> None:
            self._flash_until.pop(key_id, None)
            self._btn_states[key_id] = "__force__"
            self._refresh_button_states()

        QTimer.singleShot(140, restore)

    def _update_preview(self) -> None:
        shown = self._buffer.replace("\n", " ↵ ")
        if len(shown) > 72:
            shown = "..." + shown[-69:]
        self.preview_label.setText(f"Typed: {shown or '...'}")

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.visibility_changed.emit(True)

    def hideEvent(self, event) -> None:  # noqa: N802
        self.clear_pointers()
        super().hideEvent(event)
        self.visibility_changed.emit(False)

    def closeEvent(self, event) -> None:  # noqa: N802
        # Hiding instead of destroying keeps state consistent and signals MainWindow.
        event.ignore()
        self.hide()
