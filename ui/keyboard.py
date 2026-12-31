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

from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtWidgets import QGridLayout, QLabel, QPushButton, QVBoxLayout, QWidget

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
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        # Never steal focus from the app the user is typing into!
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setMinimumSize(720, 240)
        self.resize(980, 280)

        self._shift = False
        self._caps = False
        self._buffer = ""
        self._buttons: Dict[str, QPushButton] = {}
        self._btn_states: Dict[str, str] = {}
        self._hover_keys: Dict[int, Optional[str]] = {0: None, 1: None}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 10)
        layout.setSpacing(6)

        self.info_label = QLabel("Pinch a key to type  |  Cyan dot = Hand 1, Pink dot = Hand 2  |  Open palm / Hide closes keyboard")
        self.info_label.setStyleSheet("color: #67e8f9; font-size: 12px; font-weight: 600; padding: 2px 4px;")
        layout.addWidget(self.info_label)

        self.preview_label = QLabel("Typed: ...")
        self.preview_label.setStyleSheet(
            "background: #06121e; border: 1px solid #164e63; border-radius: 6px; "
            "color: #e0f2fe; font-family: Consolas, monospace; font-size: 13px; padding: 4px 8px;"
        )
        self.preview_label.setMinimumHeight(28)
        layout.addWidget(self.preview_label)

        self.keys_host = QWidget(self)
        grid = QGridLayout(self.keys_host)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(5)
        grid.setVerticalSpacing(5)

        for r, row in enumerate(KEY_ROWS):
            col = 0
            for key_id, label, span in row:
                btn = QPushButton(label)
                btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn.setProperty("keyId", key_id)
                btn.setProperty("vstate", "normal")
                btn.setMinimumHeight(34)
                btn.clicked.connect(lambda _checked=False, k=key_id: self.press_key(k))
                grid.addWidget(btn, r, col, 1, span)
                self._buttons[key_id] = btn
                self._btn_states[key_id] = "normal"
                col += span
            grid.setColumnStretch(15, 0)

        layout.addWidget(self.keys_host, 1)

        # Floating cursor dots (children of keyboard, transparent to mouse hit-testing)
        self.dot1 = QLabel(self)
        self.dot1.setFixedSize(22, 22)
        self.dot1.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.dot1.setStyleSheet("background: rgba(34, 211, 238, 170); border: 2px solid #ffffff; border-radius: 11px;")
        self.dot1.hide()

        self.dot2 = QLabel(self)
        self.dot2.setFixedSize(22, 22)
        self.dot2.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.dot2.setStyleSheet("background: rgba(244, 114, 182, 170); border: 2px solid #ffffff; border-radius: 11px;")
        self.dot2.hide()

        self._apply_styles()

    def _apply_styles(self) -> None:
        self.setStyleSheet("""
            QWidget { background: #0a1624; color: #e0f2fe; font-family: 'Segoe UI'; }
            QPushButton {
                background: #10253a; color: #dff6ff;
                border: 2px solid #1e4b68; border-radius: 7px;
                font-size: 13px; font-weight: 600; padding: 2px;
            }
            QPushButton[vstate="hover1"] { border: 2px solid #22d3ee; background: #123f52; color: #ffffff; }
            QPushButton[vstate="hover2"] { border: 2px solid #f472b6; background: #3b1b34; color: #ffffff; }
            QPushButton[vstate="hover_both"] { border: 2px solid #a78bfa; background: #2d2560; color: #ffffff; }
            QPushButton[vstate="toggled"] { border: 2px solid #34d399; background: #0f3d34; color: #a7f3d0; }
            QPushButton[vstate="hover1_toggle"] { border: 2px solid #22d3ee; background: #145a50; color: #ffffff; }
            QPushButton[vstate="flash"] { background: #22d3ee; color: #04121d; border: 2px solid #ffffff; }
        """)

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
        pt = QPoint(int(x), int(y))
        for key_id, btn in self._buttons.items():
            if self._button_rect_in_self(btn).contains(pt):
                return key_id
        return None

    def key_at_normalized(self, nx: float, ny: float) -> Optional[str]:
        if not (0.0 <= nx <= 1.0 and 0.0 <= ny <= 1.0):
            return None
        x = int(nx * max(self.width(), 1))
        y = int(ny * max(self.height(), 1))
        return self.key_at_pixel(x, y)

    def button_center_normalized(self, key_id: str) -> Optional[Tuple[float, float]]:
        btn = self._buttons.get(key_id)
        if btn is None:
            return None
        rect = self._button_rect_in_self(btn)
        cx = rect.x() + rect.width() / 2.0
        cy = rect.y() + rect.height() / 2.0
        return (cx / max(self.width(), 1), cy / max(self.height(), 1))

    # ---- Live hand pointers ----

    def update_pointers(self, pointers: List[Tuple[int, float, float, bool]]) -> None:
        """Update Hand 1 / Hand 2 cursor dots and hovered key highlights.

        pointers: list of (slot, nx, ny, is_pinching)
        """
        self._hover_keys = {0: None, 1: None}
        dots = {0: self.dot1, 1: self.dot2}
        active_slots = set()

        for slot, nx, ny, pinching in pointers[:2]:
            if slot not in dots:
                continue
            active_slots.add(slot)
            x = max(0, min(self.width(), int(nx * self.width())))
            y = max(0, min(self.height(), int(ny * self.height())))
            dot = dots[slot]
            size = 28 if pinching else 22
            dot.resize(size, size)
            dot.move(x - size // 2, y - size // 2)
            dot.show()
            dot.raise_()
            self._hover_keys[slot] = self.key_at_pixel(x, y)

        for slot, dot in dots.items():
            if slot not in active_slots:
                dot.hide()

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
            if key_id == h1 and key_id == h2:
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
        btn.setProperty("vstate", "flash")
        self.style().unpolish(btn)
        self.style().polish(btn)

        def restore() -> None:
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
