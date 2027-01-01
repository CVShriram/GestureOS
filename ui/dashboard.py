"""PySide6 dashboard for GestureOS.

Includes:
- Main control dashboard
- Small always-on-top camera feedback window (top-right) showing live actions
- Background worker for camera + hand tracking + gesture execution
"""

from __future__ import annotations

import math
import time
from collections import deque
from pathlib import Path
from typing import Deque, Dict, Optional, Tuple

import cv2
import numpy as np
from PySide6.QtCore import QObject, QPoint, QRect, Qt, QThread, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QFont, QImage, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.action_manager import ActionManager
from core.app_launcher import APP_PRESETS
from core.audio_detector import SnapDetector
from core.camera import Camera
from core.config_manager import SUPPORTED_ACTIONS, SUPPORTED_GESTURES, ConfigManager
from core.gesture_recognizer import GestureRecognizer, is_pinch_contact, pinch_distance, _is_two_finger_move, _finger_states
from core.hand_tracker import HandTracker
from core.hotkeys import GlobalHotkeys
from ui.keyboard import OnScreenKeyboard


def _cv_to_qpixmap(frame_bgr: np.ndarray) -> QPixmap:
    rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
    h, w, ch = rgb.shape
    bytes_per_line = ch * w
    image = QImage(rgb.data, w, h, bytes_per_line, QImage.Format.Format_RGB888).copy()
    return QPixmap.fromImage(image)


def _is_two_finger_pose(lm) -> bool:
    """True when index+middle are up together and ring/pinky are folded (scroll pose).
    Used to suppress accidental pinch-clicks while scrolling."""
    try:
        states = _finger_states(lm, "Right")
        return _is_two_finger_move(states, lm)
    except Exception:
        return False


class AudioBridge(QObject):
    snap = Signal(int)
    activated = Signal()
    status = Signal(str)


class GestureWorker(QObject):
    frame_ready = Signal(object)  # BGR numpy frame
    status_ready = Signal(dict)
    log_ready = Signal(str)
    keyboard_toggle_requested = Signal()
    keyboard_key_pinch = Signal(int, float, float)  # (hand_slot, keyboard_nx, keyboard_ny)

    PINCH_ENTER = 0.40          # normalized thumb-index distance to begin a pinch (forgiving)
    PINCH_RELEASE = 0.56        # must open fingers past this to release the latch
    PINCH_AIM_HOLD = 0.50       # freeze hover aim while fingers converge (< 0.50) into a pinch
    PINCH_CONFIRM_FRAMES = 2    # consecutive pinch frames required (rejects 1-frame jitter)
    PINCH_COOLDOWN = 0.10       # brief anti-bounce only; release latch is the real guard
    OPEN_PALM_CLOSE_SECONDS = 1.0    # single sustained open palm closes keyboard (as before)
    TWO_PALM_CLOSE_SECONDS = 0.35    # both open palms lifted together close keyboard quickly
    OPEN_PALM_OPEN_SECONDS = 0.20    # clean desktop open-palm hold opens keyboard (incl. after pinch)
    PINCH_TO_PALM_DELAY = 0.20       # brief settle after click so finger unfurl doesn't count
    DESK_CLICK_RECOVERY_SECONDS = 2.5   # after a click, block fist/app/scroll/Alt+Tab briefly
    DESK_FIST_HOLD_SECONDS = 1.0        # deliberate fist hold to minimize all (never accidental)

    def __init__(self, config_manager: ConfigManager):
        super().__init__()
        self.config_manager = config_manager
        settings = self.config_manager.get_settings()
        cam_index = int(settings.get("camera_index", 0))
        self.camera = Camera(index=cam_index, width=960, height=540)
        self.tracker = HandTracker(max_num_hands=2, detection_confidence=0.7, tracking_confidence=0.6)
        self.recognizer = GestureRecognizer(pinch_threshold=0.40)
        self.action_manager = ActionManager(logger=self._emit_log)

        self._running = False
        self._active = False  # camera/gesture active
        self._controls_paused = False

        # On-screen keyboard / two-hand typing state
        self._keyboard_open = False
        self._open_palm_close_armed = False
        self._open_palm_since: Optional[float] = None
        self._two_palm_since: Optional[float] = None
        # Latched when keyboard is closed by palm gesture: blocks reopening until palms are no
        # longer being shown (prevents instantly re-opening while user keeps palms raised).
        self._palm_close_latch = False
        self._last_typed_at = 0.0
        self._kb_xy: Dict[int, Tuple[float, float]] = {}
        self._kb_aim_xy: Dict[int, Tuple[float, float]] = {}
        self._pinch_active: Dict[int, bool] = {0: False, 1: False}
        self._pinch_frames: Dict[int, int] = {0: 0, 1: 0}
        self._last_pinch_time: Dict[int, float] = {0: 0.0, 1: 0.0}
        self._last_h2_click_time = 0.0
        self._h2_pinch_active = False

        # Desktop mouse mode: pinch-to-click latch + guards so pinching/selecting never
        # minimizes windows (`fist` -> Win+D); open palm opens keyboard after a clean hold.
        self._desk_pinch_latch = False
        self._desk_pinch_frames = 0
        self._last_desk_click_at = -100.0
        self._last_desk_pinch_seen_at = -100.0
        self._open_palm_desktop_since: Optional[float] = None
        self._fist_desktop_since: Optional[float] = None
        self._desk_aim_held = False

        self._last_gesture = "none"
        self._stable_count = 0
        self._last_executed_gesture = "none"
        self._last_action_time: Dict[str, float] = {}
        self._last_frame_time = time.time()
        self._fps = 0.0
        self._fps_smooth = 0.0

        # Cursor smoothing state
        self._cursor_x: Optional[float] = None
        self._cursor_y: Optional[float] = None
        self._last_scroll_y: Optional[float] = None
        self._scroll_accum = 0.0

        # Recent action display
        self._current_action = "None"
        self._current_gesture = "None"
        self._confidence = 0.0

    def _emit_log(self, message: str) -> None:
        self.log_ready.emit(message)

    @Slot()
    def run_loop(self) -> None:
        self._running = True
        self._emit_log("Worker started.")
        while self._running:
            if not self._active:
                # idle tick
                time.sleep(0.05)
                continue

            ok, frame = self.camera.read()
            if not ok or frame is None:
                self.status_ready.emit({"error": "Camera frame read failed."})
                time.sleep(0.05)
                continue

            settings = self.config_manager.get_settings()
            mirror = bool(settings.get("mirror_camera", True))
            if mirror:
                frame = cv2.flip(frame, 1)

            now = time.time()
            dt = max(now - self._last_frame_time, 1e-6)
            self._last_frame_time = now
            inst_fps = 1.0 / dt
            self._fps_smooth = inst_fps if self._fps_smooth == 0 else (self._fps_smooth * 0.85 + inst_fps * 0.15)
            self._fps = self._fps_smooth

            hands = self.tracker.process(frame)
            # Order hands left-to-right in the mirrored view so Hand 1 / Hand 2 stay consistent.
            hands.sort(key=lambda h: h.landmarks[0][0] if h.landmarks else 0.0)

            gesture_name = "none"
            confidence = 0.0
            action_label = "None"
            performed_message = ""
            kb_pointers: list = []

            typing_view = self._keyboard_open and not self.action_manager.controls_paused

            if hands:
                hand = hands[0]
                # In keyboard mode keep the webcam feed clean & unobstructed behind the translucent
                # keys (fingertip markers + highlights are drawn by the keyboard overlay itself).
                if not typing_view:
                    frame = self.tracker.draw(frame, hands)
                    self._draw_hand_badges(frame, hands)

                result = self.recognizer.recognize(hand)
                gesture_name = result.name
                confidence = result.confidence
                self._update_stability(gesture_name)

                stability_needed = int(settings.get("gesture_stability_frames", 6))
                stable = self._stable_count >= stability_needed
                mapping = self.config_manager.config.get("mappings", {})
                action_name = mapping.get(gesture_name, "none")

                # Scroll accumulator reset is handled in desktop scroll branch / no-hand path.

                # Pinches while typing must NOT re-arm open-palm-to-close (that closed the keyboard mid-word).
                if gesture_name not in ("open_palm", "pinch"):
                    self._open_palm_close_armed = True

                if self.action_manager.controls_paused:
                    if action_name == "pause_controls" and stable:
                        performed_message = self._maybe_execute(gesture_name, action_name, settings, now, hand, frame)
                        action_label = performed_message or "Controls paused"
                    else:
                        action_label = "Paused (Ctrl+Shift+P or Pause button to resume)"
                elif self._keyboard_open:
                    # On-screen keyboard typing mode: direct index fingertip + pinch to type.
                    kb_pointers = self._handle_keyboard_mode(hands, settings, now)
                    action_label = "Keyboard: point at a key and pinch to type"

                    two_palm_close_seconds = float(settings.get("two_palm_close_seconds", self.TWO_PALM_CLOSE_SECONDS))
                    open_palm_close_seconds = float(settings.get("open_palm_close_seconds", self.OPEN_PALM_CLOSE_SECONDS))
                    # Two palms lifted together -> close keyboard quickly ("both palms up = exit").
                    two_palms = (
                        len(hands) >= 2
                        and not any(self._pinch_active.values())
                        and all(self.recognizer.recognize(hh).name == "open_palm" for hh in hands[:2])
                    )
                    if two_palms:
                        if self._two_palm_since is None:
                            self._two_palm_since = now
                        if (now - self._two_palm_since) >= two_palm_close_seconds and (now - self._last_typed_at) >= 0.4:
                            self._two_palm_since = None
                            self._open_palm_since = None
                            self._open_palm_close_armed = False
                            # Latch so keeping both palms raised cannot instantly reopen keyboard.
                            self._palm_close_latch = True
                            self._last_executed_gesture = "open_palm"
                            self._last_action_time["toggle_keyboard"] = now
                            self.keyboard_toggle_requested.emit()
                            performed_message = "Both palms detected: closing keyboard"
                            action_label = performed_message
                    else:
                        self._two_palm_since = None

                    # Single sustained open palm still closes keyboard (existing path).
                    if (
                        not performed_message
                        and gesture_name == "open_palm"
                        and self._open_palm_close_armed
                        and not any(self._pinch_active.values())
                    ):
                        if self._open_palm_since is None:
                            self._open_palm_since = now
                        held = now - self._open_palm_since
                        if held >= open_palm_close_seconds and (now - self._last_typed_at) >= 0.8:
                            self._open_palm_since = None
                            self._open_palm_close_armed = False
                            # Latch until hand pose changes so continuing to hold this palm cannot reopen.
                            self._last_executed_gesture = "open_palm"
                            self._last_action_time["toggle_keyboard"] = now
                            self.keyboard_toggle_requested.emit()
                            performed_message = "Closing on-screen keyboard"
                            action_label = performed_message
                    elif not two_palms:
                        self._open_palm_since = None
                else:
                    performed_message, action_label = self._handle_desktop_mode(
                        hand, gesture_name, action_name, mapping, settings, now, stable, frame
                    )

                    # Second hand pinch also acts as a normal left click on desktop.
                    if len(hands) > 1 and not self._desk_pinch_latch:
                        click_msg = self._handle_secondary_hand_click(hands[1], now)
                        if click_msg and not performed_message:
                            performed_message = click_msg
                            action_label = click_msg
            else:
                self._last_gesture = "none"
                self._stable_count = 0
                self._cursor_x = None
                self._cursor_y = None
                self._last_scroll_y = None
                self._scroll_accum = 0.0
                # Do NOT clear pinch latches here: brief tracking dropouts mid-pinch
                # used to re-arm the latch and fire/click twice. Latches clear only on release.
                self._open_palm_since = None
                self._two_palm_since = None
                self._open_palm_desktop_since = None
                self._fist_desktop_since = None
                self._desk_pinch_frames = 0
                self._desk_aim_held = False
                self._h2_pinch_active = False
                # Keep _palm_close_latch: user may still be holding palms up while tracking drops.
                if self._keyboard_open:
                    action_label = "Keyboard open: show your hands to type"
                elif self.action_manager.controls_paused:
                    action_label = "Paused (no hand detected)"

            self._current_gesture = SUPPORTED_GESTURES.get(gesture_name, gesture_name).title() if gesture_name != "none" else "None"
            self._confidence = confidence
            if performed_message:
                self._current_action = performed_message
            elif action_label != "None":
                self._current_action = action_label

            if not typing_view:
                self._draw_overlay(frame, self._current_gesture, self._current_action, self._fps, self.action_manager.controls_paused)

            self.frame_ready.emit(frame)
            self.status_ready.emit(
                {
                    "gesture": self._current_gesture,
                    "confidence": confidence,
                    "action": self._current_action,
                    "fps": self._fps,
                    "active": self._active,
                    "paused": self.action_manager.controls_paused,
                    "hand_detected": bool(hands),
                    "hands_count": len(hands),
                    "keyboard_open": self._keyboard_open,
                    "kb_pointers": kb_pointers,
                }
            )

            # small sleep to avoid pegging CPU too hard; camera also limits.
            time.sleep(0.01)

        # cleanup
        self.camera.stop()
        self._emit_log("Worker stopped.")

    def _draw_hand_badges(self, frame: np.ndarray, hands: list) -> None:
        colors = [(238, 211, 34), (182, 114, 244)]  # BGR: cyan for H1, pink for H2
        names = ["H1", "H2"]
        for idx, h in enumerate(hands[:2]):
            if len(h.pixels) <= 5:
                continue
            x, y = h.pixels[5]
            col = colors[idx]
            cv2.circle(frame, (x, y), 13, col, -1)
            cv2.putText(frame, names[idx], (x - 11, y + 5), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (10, 15, 25), 2, cv2.LINE_AA)
            # Highlight index fingertip so aiming on keyboard is obvious.
            ix, iy = h.pixels[8]
            cv2.circle(frame, (ix, iy), 9, col, 2)

    def _smooth_kb_point(self, slot: int, raw_x: float, raw_y: float, settings: dict) -> Tuple[float, float]:
        """Speed-adaptive smoothing: low-pass at rest (kills jitter), fast follow on motion (no lag)."""
        prev = self._kb_xy.get(slot)
        if prev is None:
            return (raw_x, raw_y)
        base_setting = float(settings.get("cursor_smoothing", 0.35))
        if base_setting >= 0.99:
            return (raw_x, raw_y)
        dx = raw_x - prev[0]
        dy = raw_y - prev[1]
        movement = math.hypot(dx, dy)
        rest_alpha = min(0.32, max(0.18, base_setting * 0.7))
        alpha = rest_alpha + min(0.92 - rest_alpha, movement * 28.0)
        return (prev[0] + dx * alpha, prev[1] + dy * alpha)

    def _handle_keyboard_mode(self, hands: list, settings: dict, now: float) -> list:
        """Direct fingertip mapping + pinch latch for overlay typing.

        `hand.landmarks` were measured on the (already mirrored) camera frame and the keyboard
        overlay sits directly on that displayed image, so fingertip (lm[8]) normalized coords
        map 1:1 (identity) onto the keyboard overlay with no margin stretching.
        """
        pinch_enter = float(settings.get("pinch_enter", self.PINCH_ENTER))
        pinch_release = float(settings.get("pinch_release", self.PINCH_RELEASE))
        pinch_aim_hold = float(settings.get("pinch_aim_hold", self.PINCH_AIM_HOLD))
        pinch_confirm = int(settings.get("pinch_confirm_frames", self.PINCH_CONFIRM_FRAMES))
        pinch_cooldown = float(settings.get("pinch_cooldown_seconds", self.PINCH_COOLDOWN))
        pointers: list = []
        for slot, hand in enumerate(hands[:2]):
            lm = hand.landmarks
            if len(lm) <= 17:
                continue
            raw_x = min(max(float(lm[8][0]), 0.0), 1.0)
            raw_y = min(max(float(lm[8][1]), 0.0), 1.0)
            sx, sy = self._smooth_kb_point(slot, raw_x, raw_y, settings)
            self._kb_xy[slot] = (sx, sy)

            pd = pinch_distance(lm)
            active = self._pinch_active.get(slot, False)
            emit_now = False

            if active:
                # Require a clear release before any further keypress (consecutive identical
                # letters still work through separate pinches).
                if pd > pinch_release:
                    active = False
                    self._pinch_frames[slot] = 0
            else:
                if pd < pinch_enter:
                    self._pinch_frames[slot] = self._pinch_frames.get(slot, 0) + 1
                    if (
                        self._pinch_frames[slot] >= max(1, pinch_confirm)
                        and now - self._last_pinch_time.get(slot, 0.0) >= max(0.0, pinch_cooldown)
                    ):
                        active = True
                        self._last_pinch_time[slot] = now
                        self._last_typed_at = now
                        emit_now = True
                else:
                    self._pinch_frames[slot] = 0

            # Track fingertip only while fingers are clearly apart. During convergence and the
            # pinch itself, keep the pre-pinch aim so index curl cannot drift to a neighbor.
            if not active and pd >= pinch_aim_hold:
                self._kb_aim_xy[slot] = (sx, sy)

            self._pinch_active[slot] = active
            aim = self._kb_aim_xy.get(slot, (sx, sy))
            if emit_now:
                self.keyboard_key_pinch.emit(slot, aim[0], aim[1])
            # While pinching, pointer/highlight stay on the frozen aim so the highlighted key
            # before pinching is exactly the key that gets typed.
            pointers.append((slot, aim[0], aim[1], active))
        return pointers

    def _handle_desktop_mode(
        self,
        hand,
        gesture_name: str,
        action_name: str,
        mapping: dict,
        settings: dict,
        now: float,
        stable: bool,
        frame,
    ) -> Tuple[str, str]:
        """Desktop control when the virtual keyboard is CLOSED.

        - Index point moves the cursor immediately (no 6-frame stability gate). Cursor stops as
          soon as thumb approaches index (pd < PINCH_AIM_HOLD) so curling to pinch never drags
          the cursor off the icon you aimed at.
        - Pinch fires ONE left click at the current cursor position after 2 close frames, with a
          release latch (must separate fingers past PINCH_RELEASE before clicking again).
        - After a pinch click, a clean open palm (held briefly) opens the keyboard so you can type
          immediately (pinch search bar -> open palm -> type -> two palms to exit).
        - While pinching or within click-recovery, `fist` (Win+D), app launches, Alt+Tab and scroll
          cannot fire. A deliberate clean fist held >= 1.0s still minimizes all.
        """
        performed_message = ""
        action_label = "Point with index finger to aim, pinch to click"
        lm = hand.landmarks
        if len(lm) < 21:
            return "", "Show your hand to control the mouse"

        pd = pinch_distance(lm)
        just_clicked = False
        pinch_mapped_to_click = mapping.get("pinch", "mouse_click") == "mouse_click"
        # Do NOT treat as a click when the user is doing a two-finger scroll pose
        # (index+middle extended together) — this prevents accidental clicks while scrolling.
        scroll_pose = gesture_name == "two_finger_move" or mapping.get("two_finger_move") == "scroll" and gesture_name == "two_finger_move"
        two_finger_pose = bool(_is_two_finger_pose(lm))
        pinch_now = pinch_mapped_to_click and is_pinch_contact(lm, self.PINCH_ENTER) and not two_finger_pose
        palm_now = gesture_name == "open_palm"

        pinch_enter = float(settings.get("pinch_enter", self.PINCH_ENTER))
        pinch_release = float(settings.get("pinch_release", self.PINCH_RELEASE))
        pinch_aim_hold = float(settings.get("pinch_aim_hold", self.PINCH_AIM_HOLD))
        pinch_confirm = int(settings.get("pinch_confirm_frames", self.PINCH_CONFIRM_FRAMES))
        click_recovery = float(settings.get("desk_click_recovery_seconds", self.DESK_CLICK_RECOVERY_SECONDS))
        fist_hold = float(settings.get("desk_fist_hold_seconds", self.DESK_FIST_HOLD_SECONDS))
        open_palm_hold = float(settings.get("open_palm_open_seconds", self.OPEN_PALM_OPEN_SECONDS))
        pinch_to_palm_delay = float(settings.get("pinch_to_palm_delay", self.PINCH_TO_PALM_DELAY))

        if pd < pinch_release:
            self._last_desk_pinch_seen_at = now

        if self._desk_pinch_latch:
            if pd > pinch_release:
                self._desk_pinch_latch = False
                self._desk_pinch_frames = 0
        elif pinch_mapped_to_click:
            if is_pinch_contact(lm, pinch_enter) and not two_finger_pose:
                self._desk_pinch_frames += 1
                if self._desk_pinch_frames >= max(1, pinch_confirm):
                    # Latch even if inside anti-bounce cooldown so holding never machine-guns clicks.
                    self._desk_pinch_latch = True
                    self._desk_pinch_frames = 0
                    click_gap = min(0.35, max(0.15, float(settings.get("click_cooldown_seconds", 0.8)) * 0.5))
                    if now - self._last_desk_click_at >= click_gap:
                        self._last_desk_click_at = now
                        self._desk_aim_held = False
                        res = self.action_manager.perform("mouse_click")
                        if res.performed:
                            self._last_action_time["mouse_click"] = now
                            self._last_executed_gesture = "pinch"
                            self.log_ready.emit(f"{SUPPORTED_GESTURES.get('pinch', 'Pinch')} -> {res.message}")
                            just_clicked = True
            else:
                self._desk_pinch_frames = 0

        if self._desk_pinch_latch:
            # Thumb and index are close/touching: never run any other desktop gesture while pinching.
            self._open_palm_desktop_since = None
            self._fist_desktop_since = None
            if just_clicked:
                return "Left click", "Left click"
            return "", "Pinch held (release fingers to click again)"

        in_click_recovery = (now - self._last_desk_click_at) < click_recovery

        # If keyboard was closed by palm gesture, keep it closed until palms are no longer raised.
        if self._palm_close_latch:
            if palm_now:
                return "", "Palms held — lower hands to control cursor"
            self._palm_close_latch = False

        # A clean, brief palm hold opens the keyboard. This includes the natural flow:
        # point at search bar -> pinch click -> open palm -> type.
        if palm_now:
            self._open_palm_desktop_since = self._open_palm_desktop_since or now
        else:
            self._open_palm_desktop_since = None

        if gesture_name == "fist" and not in_click_recovery and (now - self._last_desk_pinch_seen_at) >= 1.5:
            if self._fist_desktop_since is None:
                self._fist_desktop_since = now
        else:
            self._fist_desktop_since = None

        if palm_now and mapping.get("open_palm") == "toggle_keyboard":
            # Clean palm hold opens keyboard (after pinch click or from a fresh palm).
            since_pinch = now - self._last_desk_pinch_seen_at
            if since_pinch < pinch_to_palm_delay:
                action_label = "Open palm to show keyboard..."
                return performed_message, action_label
            palm_hold = now - (self._open_palm_desktop_since or now)
            if palm_hold >= open_palm_hold and stable:
                performed_message = self._maybe_execute("open_palm", "toggle_keyboard", settings, now, hand, frame)
                action_label = self._action_label_for("toggle_keyboard", performed_message) or "Opening keyboard..."
            else:
                action_label = "Hold open palm to show keyboard..."
            return performed_message, action_label

        # Two-finger scroll: keep it responsive even when gesture stability flickers.
        # (User holds index+middle up together and moves hand up/down to scroll.)
        is_scroll_gesture = gesture_name == "two_finger_move"
        mapped_to_scroll = action_name == "scroll"
        if is_scroll_gesture and mapped_to_scroll:
            # Avoid accidental click latch/aim artifacts interfering.
            self._desk_aim_held = False
            performed_message = self._maybe_execute("two_finger_move", "scroll", settings, now, hand, frame)
            action_label = performed_message or "Scrolling (two fingers up/down)"
            return performed_message, action_label
        else:
            # Leaving scroll pose: reset so next scroll starts cleanly.
            self._last_scroll_y = None
            self._scroll_accum = 0.0

        if in_click_recovery:
            # After clicking an icon you naturally open/relax your fingers: allow aiming with index
            # finger but block minimize-all, scroll, app launches and Alt+Tab. Palm open is handled above.
            self._desk_aim_held = False
            if gesture_name == "index_point" and action_name == "mouse_move" and pd >= pinch_aim_hold:
                performed_message = self._maybe_execute(gesture_name, action_name, settings, now, hand, frame)
                action_label = "Aim at target and pinch to click"
            else:
                action_label = "Pinch to click, or open palm for keyboard"
            return performed_message, action_label

        if gesture_name == "index_point" and action_name == "mouse_move":
            if pd >= pinch_aim_hold:
                self._desk_aim_held = False
                performed_message = self._maybe_execute(gesture_name, action_name, settings, now, hand, frame)
                action_label = "Aim at target and pinch to click"
            else:
                # Entering pinch convergence: settle once on the exact fingertip (no smoothing lag),
                # then hold still so curling the index finger never drags off the target icon.
                if not self._desk_aim_held:
                    settle_settings = dict(settings, cursor_smoothing=1.0)
                    performed_message = self._maybe_execute(gesture_name, action_name, settle_settings, now, hand, frame)
                    self._desk_aim_held = True
                action_label = "Ready to pinch-click"
        elif action_name == "minimize_all":
            if (
                gesture_name == "fist"
                and stable
                and self._fist_desktop_since is not None
                and (now - self._fist_desktop_since) >= fist_hold
                and (now - self._last_desk_pinch_seen_at) >= 1.5
            ):
                performed_message = self._maybe_execute(gesture_name, action_name, settings, now, hand, frame)
                action_label = self._action_label_for(action_name, performed_message)
            elif gesture_name == "fist":
                action_label = f"Hold clean fist {fist_hold:.1f}s to minimize all"
        else:
            allow_pinch_discrete = gesture_name == "pinch" and not pinch_mapped_to_click
            if (stable or allow_pinch_discrete) and gesture_name != "none" and not (gesture_name == "pinch" and pinch_mapped_to_click):
                performed_message = self._maybe_execute(gesture_name, action_name, settings, now, hand, frame)
                action_label = self._action_label_for(action_name, performed_message)
            elif gesture_name not in ("pinch", "none"):
                action_label = f"Detecting {SUPPORTED_GESTURES.get(gesture_name, gesture_name)}..."

        return performed_message, action_label

    def _handle_secondary_hand_click(self, hand, now: float) -> str:
        lm = hand.landmarks
        if len(lm) < 21:
            return ""
        pd = pinch_distance(lm)
        clicked = ""
        if not self._h2_pinch_active and pd < self.PINCH_ENTER:
            self._h2_pinch_active = True
            cooldown = float(self.config_manager.get_settings().get("click_cooldown_seconds", 0.8))
            if now - self._last_h2_click_time >= max(0.4, cooldown * 0.5):
                self._last_h2_click_time = now
                res = self.action_manager.perform("mouse_click")
                if res.performed:
                    self._last_desk_click_at = now
                    clicked = "Hand 2 pinch -> Left click"
        elif self._h2_pinch_active and pd > self.PINCH_RELEASE:
            self._h2_pinch_active = False
        return clicked

    def set_keyboard_open(self, is_open: bool) -> None:
        self._keyboard_open = bool(is_open)
        if is_open:
            self._open_palm_close_armed = False
            self._open_palm_since = None
            self._two_palm_since = None
            self._palm_close_latch = False
            self._kb_xy = {}
            self._kb_aim_xy = {}
            self._pinch_frames = {0: 0, 1: 0}
            # Each hand must show open (unpinched) fingers once before typing, so opening the
            # keyboard while already pinching never types a stray character.
            self._pinch_active = {0: True, 1: True}
            self._last_pinch_time = {0: 0.0, 1: 0.0}
            self._last_typed_at = 0.0
        else:
            self._two_palm_since = None
        self._last_action_time["toggle_keyboard"] = time.time()

    def is_keyboard_open(self) -> bool:
        return self._keyboard_open

    def _action_label_for(self, action_name: str, performed_message: str) -> str:
        if performed_message:
            return performed_message
        return SUPPORTED_ACTIONS.get(action_name, action_name)

    def _update_stability(self, gesture_name: str) -> None:
        if gesture_name != self._last_executed_gesture:
            # Gesture released or changed -> re-arm toggle/discrete triggers.
            self._last_executed_gesture = "none"
        if gesture_name == self._last_gesture:
            self._stable_count += 1
        else:
            self._last_gesture = gesture_name
            self._stable_count = 1

    def _maybe_execute(self, gesture_name: str, action_name: str, settings: dict, now: float, hand, frame) -> str:
        # Continuous actions: mouse move and scroll.
        continuous = action_name in {"mouse_move", "scroll"}

        cooldown = float(settings.get("action_cooldown_seconds", 1.2))
        if action_name == "mouse_click":
            cooldown = float(settings.get("click_cooldown_seconds", 0.8))
        if action_name in {"mouse_move", "scroll"}:
            cooldown = 0.0
        if action_name == "toggle_keyboard":
            cooldown = max(1.5, cooldown)
            # Must release gesture before toggling the keyboard again (never flicker on hold).
            if self._last_executed_gesture == gesture_name:
                return ""

        last_time = self._last_action_time.get(action_name, 0.0)
        if not continuous and (now - last_time) < cooldown:
            return ""

        # For discrete gestures, also avoid repeating the same gesture continuously without release.
        if not continuous and self._last_executed_gesture == gesture_name and (now - last_time) < (cooldown * 1.5):
            return ""

        if action_name == "toggle_keyboard":
            self._last_action_time[action_name] = now
            self._last_executed_gesture = gesture_name
            self.keyboard_toggle_requested.emit()
            msg = "Toggled on-screen keyboard"
            self.log_ready.emit(f"{SUPPORTED_GESTURES.get(gesture_name, gesture_name)} -> {msg}")
            return msg

        kwargs = {}
        if action_name == "open_app":
            kwargs = {"app": self.config_manager.get_action_app(gesture_name)}
        elif action_name == "mouse_move":
            kwargs = self._compute_cursor_target(hand, settings)
            if kwargs is None:
                return ""
        elif action_name == "scroll":
            amount = self._compute_scroll_amount(hand, settings)
            if amount == 0:
                return ""
            kwargs = {"amount": amount}

        result = self.action_manager.perform(action_name, **kwargs)
        if result.performed:
            self._last_action_time[action_name] = now
            if not continuous:
                self._last_executed_gesture = gesture_name
                self.log_ready.emit(f"{SUPPORTED_GESTURES.get(gesture_name, gesture_name)} -> {result.message}")
            return result.message
        # For continuous moves, don't spam logs.
        if continuous and result.ok:
            return result.message
        if not result.ok:
            self.log_ready.emit(f"Error: {result.message}")
            return result.message
        return ""

    def _compute_cursor_target(self, hand, settings: dict) -> Optional[Dict[str, int]]:
        # Use index fingertip (8). Map normalized coords to screen with margin.
        lm = hand.landmarks
        if len(lm) <= 8:
            return None
        ix, iy = lm[8][0], lm[8][1]
        # Margin so user can reach edges comfortably.
        margin = 0.12
        x = (ix - margin) / (1 - 2 * margin)
        y = (iy - margin) / (1 - 2 * margin)
        x = min(max(x, 0.0), 1.0)
        y = min(max(y, 0.0), 1.0)

        # Read screen size via pyautogui (avoids calling Qt GUI APIs from worker thread).
        try:
            import pyautogui as _pag

            screen_w, screen_h = _pag.size()
        except Exception:
            return None
        target_x = x * (screen_w - 1)
        target_y = y * (screen_h - 1)

        smoothing = float(settings.get("cursor_smoothing", 0.35))
        smoothing = min(max(smoothing, 0.05), 1.0)
        if self._cursor_x is None or self._cursor_y is None:
            self._cursor_x, self._cursor_y = target_x, target_y
        else:
            self._cursor_x = self._cursor_x + (target_x - self._cursor_x) * smoothing
            self._cursor_y = self._cursor_y + (target_y - self._cursor_y) * smoothing
        return {"x": int(self._cursor_x), "y": int(self._cursor_y)}

    def _compute_scroll_amount(self, hand, settings: dict) -> int:
        """Scroll by tilting the two-finger pose.
        - Hold index+middle up together (scroll pose) to activate.
        - Tilt fingers toward YOUR LEFT  -> scroll DOWN (continuous while tilted).
        - Tilt fingers toward YOUR RIGHT -> scroll UP (continuous while tilted).
        - Hold fingers straight up (vertical, ~90°) -> no scroll.
        Uses camera-frame direction (mirror mode matches user's physical left/right).
        """
        lm = hand.landmarks
        if len(lm) <= 12:
            return 0

        # Direction of the two fingers (base -> tip). Image y grows downward.
        base_x = (lm[5][0] + lm[9][0]) / 2.0
        base_y = (lm[5][1] + lm[9][1]) / 2.0
        tip_x = (lm[8][0] + lm[12][0]) / 2.0
        tip_y = (lm[8][1] + lm[12][1]) / 2.0

        dx = tip_x - base_x
        dy_up = base_y - tip_y  # positive when fingers point upward
        if dy_up < 0.02:
            # Fingers not pointing up enough; don't scroll.
            self._scroll_accum = 0.0
            return 0

        # Angle from vertical: negative = tilted to image-left, positive = tilted to image-right.
        angle_deg = math.degrees(math.atan2(dx, dy_up))

        # Dead zone around vertical so holding fingers straight up stops scrolling.
        deadzone = float(settings.get("scroll_tilt_deadzone_deg", 10.0))
        deadzone = min(max(deadzone, 0.0), 45.0)
        if abs(angle_deg) <= deadzone:
            self._scroll_accum = 0.0
            return 0

        sens = float(settings.get("scroll_sensitivity", 28))
        sens = min(max(sens, 1.0), 100.0)
        speed_gain = float(settings.get("scroll_speed_gain", 2.4))
        speed_gain = min(max(speed_gain, 0.2), 10.0)
        # Speed scales with tilt amount (more tilt = faster).
        magnitude = (abs(angle_deg) - deadzone) / 25.0  # ~0..2+
        magnitude = max(0.35, min(magnitude, 3.0))
        speed = (speed_gain + (sens / 10.0)) * magnitude
        # User-left tilt (negative angle) => scroll down (negative). Right tilt => scroll up.
        direction = -1 if angle_deg < 0 else 1
        self._scroll_accum += direction * speed

        ticks = int(self._scroll_accum)
        if ticks != 0:
            self._scroll_accum -= ticks
            ticks = max(-60, min(60, ticks))
        return ticks

    def _draw_overlay(self, frame: np.ndarray, gesture: str, action: str, fps: float, paused: bool) -> None:
        h, w = frame.shape[:2]
        # Top banner
        cv2.rectangle(frame, (0, 0), (w, 72), (15, 20, 30), -1)
        cv2.rectangle(frame, (0, 0), (w, 72), (0, 200, 255), 1)
        cv2.putText(frame, "GestureOS", (12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 230, 255), 2, cv2.LINE_AA)
        status = "PAUSED" if paused else "ACTIVE"
        status_color = (0, 200, 255) if not paused else (80, 180, 255)
        cv2.putText(frame, f"{status} | FPS: {fps:.1f}", (12, 56), cv2.FONT_HERSHEY_SIMPLEX, 0.55, status_color, 1, cv2.LINE_AA)

        # Bottom info bar
        cv2.rectangle(frame, (0, h - 58), (w, h), (15, 20, 30), -1)
        cv2.rectangle(frame, (0, h - 58), (w, h), (0, 200, 255), 1)
        cv2.putText(frame, f"Gesture: {gesture}", (12, h - 34), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (220, 240, 255), 1, cv2.LINE_AA)
        cv2.putText(frame, f"Action: {action[:60]}", (12, h - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (120, 255, 200), 1, cv2.LINE_AA)

    # ---- Controls called from UI thread ----

    def activate(self) -> Tuple[bool, str]:
        if not self.tracker.available:
            err = self.tracker.import_error
            msg = f"MediaPipe not available: {err}" if err else "MediaPipe not available"
            self.log_ready.emit(msg)
            return False, msg
        ok = self.camera.start()
        if not ok:
            msg = "Could not open webcam. Check camera permissions/connection."
            self.log_ready.emit(msg)
            return False, msg
        self._active = True
        self._last_gesture = "none"
        self._stable_count = 0
        self._last_executed_gesture = "none"
        self.log_ready.emit("Camera activated.")
        return True, "Camera activated"

    def deactivate(self) -> None:
        self._active = False
        self.camera.stop()
        self._cursor_x = None
        self._cursor_y = None
        self._last_scroll_y = None
        self.log_ready.emit("Camera deactivated (released).")
        # Emit a blank status update
        self.status_ready.emit({"gesture": "None", "confidence": 0.0, "action": "Camera off", "fps": 0.0, "active": False, "paused": self.action_manager.controls_paused, "hand_detected": False})

    def stop(self) -> None:
        self._running = False
        self._active = False
        self.camera.stop()

    def toggle_pause(self) -> bool:
        self.action_manager.set_paused(not self.action_manager.controls_paused)
        self._controls_paused = self.action_manager.controls_paused
        state = "paused" if self.action_manager.controls_paused else "resumed"
        self.log_ready.emit(f"Controls {state}.")
        return self.action_manager.controls_paused

    def set_paused(self, paused: bool) -> None:
        self.action_manager.set_paused(paused)
        self._controls_paused = self.action_manager.controls_paused

    def is_active(self) -> bool:
        return self._active

    def is_paused(self) -> bool:
        return self.action_manager.controls_paused


class CameraPreviewWindow(QWidget):
    """Small always-on-top window showing camera + action feedback."""

    geometry_changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("GestureOS Preview")
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setMinimumSize(320, 240)
        self.resize(360, 270)
        self.video_label = QLabel("Camera inactive")
        self.video_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.video_label.setStyleSheet("background: #0b1220; color: #7dd3fc; border: 1px solid #164e63; border-radius: 8px;")
        self.video_label.setMinimumHeight(200)
        self.video_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.status_label = QLabel("Gesture: None")
        self.status_label.setStyleSheet("color: #a5f3fc; font-size: 12px; padding: 4px;")
        self.action_label = QLabel("Action: None")
        self.action_label.setStyleSheet("color: #67e8f9; font-size: 12px; padding: 4px;")
        self.action_label.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        layout.addWidget(self.video_label, 1)
        layout.addWidget(self.status_label)
        layout.addWidget(self.action_label)
        self._last_pixmap = None

    def update_frame(self, frame_bgr: np.ndarray) -> None:
        pix = _cv_to_qpixmap(frame_bgr)
        self._last_pixmap = pix
        self._render_pixmap()

    def update_status(self, gesture: str, action: str) -> None:
        self.status_label.setText(f"Gesture: {gesture}")
        self.action_label.setText(f"Action: {action}")

    def set_inactive(self) -> None:
        self.video_label.setText("Camera inactive")
        self.video_label.setPixmap(QPixmap())
        self.status_label.setText("Gesture: None")
        self.action_label.setText("Action: Camera off")
        self._last_pixmap = None

    def video_display_global_rect(self) -> QRect:
        """Global screen rect actually occupied by the webcam image inside video_label.

        Matches QLabel's AlignCenter + KeepAspectRatio placement (accounting for letterboxing
        and the 1px border via contentsRect), so overlay keys align 1:1 with video pixels.
        """
        lbl = self.video_label
        cr = lbl.contentsRect()
        top_left = lbl.mapToGlobal(cr.topLeft())
        area_w, area_h = max(cr.width(), 1), max(cr.height(), 1)
        pm = lbl.pixmap()
        if pm is not None and not pm.isNull():
            # QLabel draws lbl.pixmap() at its native size centered inside contentsRect().
            w, h = min(pm.width(), area_w), min(pm.height(), area_h)
        else:
            w, h = area_w, area_h
        x = top_left.x() + (area_w - w) // 2
        y = top_left.y() + (area_h - h) // 2
        return QRect(x, y, w, h)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._render_pixmap()
        self.geometry_changed.emit()

    def moveEvent(self, event) -> None:  # noqa: N802
        super().moveEvent(event)
        self.geometry_changed.emit()

    def _render_pixmap(self) -> None:
        if self._last_pixmap is None:
            return
        scaled = self._last_pixmap.scaled(self.video_label.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self.video_label.setPixmap(scaled)


class MainWindow(QMainWindow):
    def __init__(self, config_manager: ConfigManager):
        super().__init__()
        self.config_manager = config_manager
        self.setWindowTitle("GestureOS – AI-Powered Touchless Desktop Controller")
        self.resize(1380, 860)
        self.setMinimumSize(1100, 720)
        self.preview_window = CameraPreviewWindow()
        self.keyboard_window = OnScreenKeyboard()
        self._preview_restore_geom: Optional[QRect] = None
        self._last_kb_raise = 0.0
        self.audio_bridge = AudioBridge()
        self.worker_thread = QThread(self)
        self.worker = GestureWorker(self.config_manager)
        self.worker.moveToThread(self.worker_thread)
        self.worker_thread.started.connect(self.worker.run_loop)
        self.worker.frame_ready.connect(self.on_frame)
        self.worker.status_ready.connect(self.on_status)
        self.worker.log_ready.connect(self.log)
        self.worker.keyboard_toggle_requested.connect(self.toggle_keyboard_window)
        self.worker.keyboard_key_pinch.connect(self.on_keyboard_pinch)

        self.keyboard_window.type_requested.connect(self.on_virtual_key)
        self.keyboard_window.hide_requested.connect(self.hide_keyboard_window)
        self.keyboard_window.visibility_changed.connect(self.on_keyboard_visibility_changed)
        self.preview_window.geometry_changed.connect(self._on_preview_geometry_changed)
        settings = self.config_manager.get_settings()
        self.snap_detector = SnapDetector(
            snap_threshold=float(settings.get("snap_threshold", 0.18)),
            min_interval=float(settings.get("snap_min_interval", 0.15)),
            max_interval=float(settings.get("snap_max_interval", 0.75)),
            on_snap=lambda c: self.audio_bridge.snap.emit(c),
            on_activate=lambda: self.audio_bridge.activated.emit(),
            on_status=lambda s: self.audio_bridge.status.emit(s),
        )
        self.audio_bridge.snap.connect(self.on_snap_count)
        self.audio_bridge.activated.connect(self.on_snap_activate)
        self.audio_bridge.status.connect(self.on_audio_status)
        self._camera_active = False
        self._mic_active = False
        self._toast_widget: Optional[QWidget] = None
        self._build_ui()
        self._apply_style()
        self._bind_shortcuts()
        self._setup_global_hotkeys()
        self.worker_thread.start()
        QTimer.singleShot(300, self.start_microphone)
        self._position_preview_window()
        self._position_keyboard_window()
        self._refresh_guide_text()
        self._sync_settings_ui_from_config()
        self.log("GestureOS ready. Snap 3 times to activate camera, or use Start Camera.")

    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(16, 16, 16, 16)
        outer.setSpacing(12)
        header = QFrame(); header.setObjectName("headerCard")
        hl = QHBoxLayout(header); hl.setContentsMargins(16, 12, 16, 12)
        title_box = QVBoxLayout()
        title = QLabel("GestureOS"); title.setObjectName("title")
        subtitle = QLabel("AI-Powered Touchless Desktop Controller"); subtitle.setObjectName("subtitle")
        title_box.addWidget(title); title_box.addWidget(subtitle)
        hl.addLayout(title_box); hl.addStretch(1)
        self.chip_mic = QLabel("MIC: OFF"); self.chip_cam = QLabel("CAM: OFF"); self.chip_state = QLabel("STANDBY")
        for chip in (self.chip_mic, self.chip_cam, self.chip_state):
            chip.setObjectName("statusChip"); hl.addWidget(chip)
        outer.addWidget(header)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        outer.addWidget(splitter, 1)
        left = QWidget(); left_l = QVBoxLayout(left); left_l.setContentsMargins(0,0,0,0); left_l.setSpacing(12)
        cam_card = QFrame(); cam_card.setObjectName("card")
        cam_l = QVBoxLayout(cam_card); cam_l.setContentsMargins(12,12,12,12)
        cam_title = QLabel("Live Camera & Hand Tracking"); cam_title.setObjectName("sectionTitle"); cam_l.addWidget(cam_title)
        self.video_label = QLabel("Camera is in standby.\nSnap 3 times or press Start Camera.")
        self.video_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.video_label.setMinimumSize(640, 420)
        self.video_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.video_label.setObjectName("videoArea")
        cam_l.addWidget(self.video_label, 1)
        controls_row = QHBoxLayout()
        self.btn_start_cam = QPushButton("Start Camera")
        self.btn_stop_cam = QPushButton("Stop Camera")
        self.btn_pause = QPushButton("Pause/Resume Controls")
        self.btn_preview = QPushButton("Show Preview Window")
        self.btn_start_mic = QPushButton("Start Mic Listening")
        self.btn_stop_mic = QPushButton("Stop Mic")
        self.btn_keyboard = QPushButton("Show Keyboard (Ctrl+Shift+K)")
        for b in (self.btn_start_cam, self.btn_stop_cam, self.btn_pause, self.btn_keyboard, self.btn_preview, self.btn_start_mic, self.btn_stop_mic):
            controls_row.addWidget(b)
        controls_row.addStretch(1); cam_l.addLayout(controls_row)
        left_l.addWidget(cam_card, 3)
        log_card = QFrame(); log_card.setObjectName("card")
        log_l = QVBoxLayout(log_card); log_l.setContentsMargins(12,12,12,12)
        log_title = QLabel("Activity Log"); log_title.setObjectName("sectionTitle"); log_l.addWidget(log_title)
        self.log_text = QTextEdit(); self.log_text.setReadOnly(True); self.log_text.setObjectName("logText")
        log_l.addWidget(self.log_text); left_l.addWidget(log_card, 2)
        splitter.addWidget(left)

        right = QWidget(); right_l = QVBoxLayout(right); right_l.setContentsMargins(0,0,0,0); right_l.setSpacing(12)
        status_card = QFrame(); status_card.setObjectName("card")
        sl = QGridLayout(status_card); sl.setContentsMargins(12,12,12,12); sl.setHorizontalSpacing(10); sl.setVerticalSpacing(8)
        st = QLabel("System Status"); st.setObjectName("sectionTitle"); sl.addWidget(st, 0, 0, 1, 2)
        self.lbl_mode = QLabel("Standby"); self.lbl_gesture = QLabel("None"); self.lbl_action = QLabel("None")
        self.lbl_conf = QLabel("0%"); self.lbl_fps = QLabel("0.0"); self.lbl_audio = QLabel("Mic: off")
        self.lbl_hint = QLabel("Shortcuts (global): Ctrl+Shift+E camera, Ctrl+Shift+K keyboard, Ctrl+Shift+M mic, Ctrl+Shift+P pause, Ctrl+Shift+X emergency stop, Ctrl+Shift+Q quit.")
        self.lbl_hint.setWordWrap(True); self.lbl_hint.setObjectName("muted")
        rows = [("Mode", self.lbl_mode), ("Detected Gesture", self.lbl_gesture), ("Current Action", self.lbl_action), ("Confidence", self.lbl_conf), ("FPS", self.lbl_fps), ("Audio", self.lbl_audio)]
        for i, (name, value) in enumerate(rows, start=1):
            k = QLabel(name); k.setObjectName("fieldLabel"); value.setObjectName("fieldValue")
            sl.addWidget(k, i, 0); sl.addWidget(value, i, 1)
        sl.addWidget(self.lbl_hint, len(rows)+1, 0, 1, 2)
        right_l.addWidget(status_card)

        guide_card = QFrame(); guide_card.setObjectName("card")
        gl = QVBoxLayout(guide_card); gl.setContentsMargins(12,12,12,12)
        gtitle = QLabel("Gesture Reference (live)"); gtitle.setObjectName("sectionTitle"); gl.addWidget(gtitle)
        self.guide_label = QLabel("")
        self.guide_label.setObjectName("guideText"); self.guide_label.setWordWrap(True); gl.addWidget(self.guide_label)
        kb_note = QLabel("On-screen keyboard: point with your index finger(s) and pinch to type. Use BOTH hands at once! Pinching Hide (or open palm again) closes it.")
        kb_note.setObjectName("muted"); kb_note.setWordWrap(True); gl.addWidget(kb_note)
        right_l.addWidget(guide_card)

        settings_card = QFrame(); settings_card.setObjectName("card")
        sgl = QVBoxLayout(settings_card); sgl.setContentsMargins(12,12,12,12)
        stitle = QLabel("Settings (Gesture Mapping & Apps)"); stitle.setObjectName("sectionTitle"); sgl.addWidget(stitle)
        app_hint = QLabel("For 'Open custom app', type an app name (chrome, opencode, spotify, edge...) or click Browse to pick any .exe.")
        app_hint.setObjectName("muted"); app_hint.setWordWrap(True); sgl.addWidget(app_hint)
        self.mapping_combos: Dict[str, QComboBox] = {}
        self.app_target_widgets: Dict[str, QWidget] = {}
        self.app_target_combos: Dict[str, QComboBox] = {}
        scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll_content = QWidget(); form = QGridLayout(scroll_content)
        form.setContentsMargins(0,0,0,0); form.setHorizontalSpacing(6); form.setVerticalSpacing(6)
        mappings = self.config_manager.config.get("mappings", {})
        for row, (gesture_key, gesture_label) in enumerate(SUPPORTED_GESTURES.items()):
            lbl = QLabel(gesture_label); lbl.setObjectName("fieldLabel")
            combo = QComboBox()
            for action_key, action_label in SUPPORTED_ACTIONS.items():
                combo.addItem(action_label, action_key)
            current_action = mappings.get(gesture_key, "none")
            idx = combo.findData(current_action); combo.setCurrentIndex(max(0, idx))
            combo.currentIndexChanged.connect(lambda _i, g=gesture_key, c=combo: self.on_mapping_changed(g, c))
            self.mapping_combos[gesture_key] = combo

            target_wrap = QWidget()
            tw_l = QHBoxLayout(target_wrap); tw_l.setContentsMargins(0, 0, 0, 0); tw_l.setSpacing(4)
            app_combo = QComboBox(); app_combo.setEditable(True)
            for preset_key in APP_PRESETS.keys():
                app_combo.addItem(preset_key)
            current_app = self.config_manager.get_action_app(gesture_key)
            if app_combo.findText(current_app) < 0:
                app_combo.addItem(current_app)
            app_combo.setCurrentText(current_app)
            app_combo.activated.connect(lambda _i, g=gesture_key: self.on_app_target_changed(g))
            if app_combo.lineEdit() is not None:
                app_combo.lineEdit().editingFinished.connect(lambda g=gesture_key: self.on_app_target_changed(g))
            browse_btn = QPushButton("Browse"); browse_btn.setFixedWidth(62)
            browse_btn.clicked.connect(lambda _checked=False, g=gesture_key: self.browse_app_for_gesture(g))
            tw_l.addWidget(app_combo, 1); tw_l.addWidget(browse_btn)

            self.app_target_combos[gesture_key] = app_combo
            self.app_target_widgets[gesture_key] = target_wrap
            target_wrap.setVisible(current_action == "open_app")

            form.addWidget(lbl, row, 0); form.addWidget(combo, row, 1); form.addWidget(target_wrap, row, 2)
        form.setColumnStretch(1, 1); form.setColumnStretch(2, 1)
        scroll.setWidget(scroll_content); sgl.addWidget(scroll, 1)
        tuning = QGridLayout()
        tuning.setHorizontalSpacing(8)
        tuning.setVerticalSpacing(6)
        s = self.config_manager.get_settings()

        def spin_d(minv, maxv, step, val, suffix=""):
            w = QDoubleSpinBox(); w.setRange(minv, maxv); w.setSingleStep(step); w.setDecimals(2); w.setValue(float(val))
            if suffix: w.setSuffix(suffix)
            return w
        def spin_i(minv, maxv, val, suffix=""):
            w = QSpinBox(); w.setRange(minv, maxv); w.setValue(int(val))
            if suffix: w.setSuffix(suffix)
            return w

        self.spin_camera_index = spin_i(0, 10, s.get("camera_index", 0))
        self.spin_stability = spin_i(1, 30, s.get("gesture_stability_frames", 6), " fr")
        self.spin_action_cd = spin_d(0.1, 10.0, 0.1, s.get("action_cooldown_seconds", 1.2), " s")
        self.spin_cursor_smooth = spin_d(0.05, 1.0, 0.05, s.get("cursor_smoothing", 0.35))
        self.spin_click_cd = spin_d(0.1, 10.0, 0.05, s.get("click_cooldown_seconds", 0.8), " s")
        self.spin_scroll_sens = spin_i(5, 120, s.get("scroll_sensitivity", 28))
        self.spin_scroll_deadzone = spin_d(0.0, 45.0, 1.0, s.get("scroll_tilt_deadzone_deg", 10.0), "°")
        self.spin_scroll_speed = spin_d(0.2, 20.0, 0.1, s.get("scroll_speed_gain", 2.4))
        self.spin_pinch_enter = spin_d(0.10, 0.95, 0.01, s.get("pinch_enter", 0.40))
        self.spin_pinch_release = spin_d(0.10, 0.99, 0.01, s.get("pinch_release", 0.56))
        self.spin_pinch_aim = spin_d(0.10, 0.99, 0.01, s.get("pinch_aim_hold", 0.50))
        self.spin_pinch_frames = spin_i(1, 10, s.get("pinch_confirm_frames", 2), " fr")
        self.spin_pinch_cd = spin_d(0.05, 5.0, 0.05, s.get("pinch_cooldown_seconds", 0.35), " s")
        self.spin_palm_open = spin_d(0.05, 5.0, 0.05, s.get("open_palm_open_seconds", 0.20), " s")
        self.spin_palm_close = spin_d(0.1, 10.0, 0.1, s.get("open_palm_close_seconds", 1.0), " s")
        self.spin_two_palm_close = spin_d(0.1, 5.0, 0.05, s.get("two_palm_close_seconds", 0.35), " s")
        self.spin_pinch_palm_delay = spin_d(0.05, 5.0, 0.05, s.get("pinch_to_palm_delay", 0.20), " s")
        self.spin_click_recovery = spin_d(0.1, 10.0, 0.1, s.get("desk_click_recovery_seconds", 2.5), " s")
        self.spin_fist_hold = spin_d(0.1, 5.0, 0.1, s.get("desk_fist_hold_seconds", 1.0), " s")
        self.spin_snap_threshold = spin_d(0.02, 1.0, 0.01, s.get("snap_threshold", 0.18))
        self.spin_snap_min = spin_d(0.05, 2.0, 0.05, s.get("snap_min_interval", 0.15), " s")
        self.spin_snap_max = spin_d(0.2, 4.0, 0.05, s.get("snap_max_interval", 0.7), " s")

        tuning_rows = [
            ("Camera index", self.spin_camera_index), ("Gesture stability", self.spin_stability),
            ("Action cooldown", self.spin_action_cd), ("Cursor smoothing", self.spin_cursor_smooth),
            ("Click cooldown", self.spin_click_cd), ("Scroll sensitivity", self.spin_scroll_sens),
            ("Scroll tilt deadzone", self.spin_scroll_deadzone), ("Scroll speed", self.spin_scroll_speed),
            ("Pinch enter", self.spin_pinch_enter), ("Pinch release", self.spin_pinch_release),
            ("Pinch aim hold", self.spin_pinch_aim), ("Pinch confirm frames", self.spin_pinch_frames),
            ("Pinch cooldown", self.spin_pinch_cd), ("Palm open hold", self.spin_palm_open),
            ("Palm close hold", self.spin_palm_close), ("Two-palm close hold", self.spin_two_palm_close),
            ("Pinch->palm delay", self.spin_pinch_palm_delay), ("Post-click recovery", self.spin_click_recovery),
            ("Fist hold (minimize)", self.spin_fist_hold), ("Snap threshold", self.spin_snap_threshold),
            ("Snap min interval", self.spin_snap_min), ("Snap max interval", self.spin_snap_max),
        ]
        for i, (label, widget) in enumerate(tuning_rows):
            r = i // 2
            c = (i % 2) * 2
            lbl = QLabel(label); lbl.setObjectName("fieldLabel")
            tuning.addWidget(lbl, r, c)
            tuning.addWidget(widget, r, c + 1)
        tuning_wrap = QWidget(); tuning_wrap.setLayout(tuning)
        sgl.addWidget(tuning_wrap)

        toggles = QHBoxLayout()
        self.chk_preview = QCheckBox("Show preview window"); self.chk_preview.setChecked(True); self.chk_preview.toggled.connect(self.on_preview_toggled)
        self.chk_mirror = QCheckBox("Mirror camera"); self.chk_mirror.setChecked(bool(s.get("mirror_camera", True))); self.chk_mirror.toggled.connect(self.on_mirror_toggled)
        toggles.addWidget(self.chk_preview); toggles.addWidget(self.chk_mirror); toggles.addStretch(1); sgl.addLayout(toggles)
        self.btn_save_settings = QPushButton("Save Settings"); self.btn_save_settings.clicked.connect(self.save_settings); sgl.addWidget(self.btn_save_settings)
        right_l.addWidget(settings_card, 1)
        splitter.addWidget(right); splitter.setSizes([820, 520])

        self.btn_start_cam.clicked.connect(self.start_camera)
        self.btn_stop_cam.clicked.connect(self.stop_camera)
        self.btn_pause.clicked.connect(self.toggle_pause)
        self.btn_preview.clicked.connect(self.show_preview_window)
        self.btn_start_mic.clicked.connect(self.start_microphone)
        self.btn_stop_mic.clicked.connect(self.stop_microphone)
        self.btn_keyboard.clicked.connect(self.toggle_keyboard_window)

    def _apply_style(self) -> None:
        self.setStyleSheet("""
            QMainWindow, QWidget { background: #070d16; color: #d9f6ff; font-family: 'Segoe UI'; }
            #headerCard { background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #0b1624, stop:1 #102235); border: 1px solid #164e63; border-radius: 14px; }
            #card { background: #0b1420; border: 1px solid #15344a; border-radius: 14px; }
            #title { font-size: 28px; font-weight: 700; color: #67e8f9; letter-spacing: 0.5px; }
            #subtitle { font-size: 13px; color: #93c5d8; }
            #sectionTitle { font-size: 14px; font-weight: 600; color: #8be9ff; margin-bottom: 4px; }
            #statusChip { background: #0f2233; border: 1px solid #1e5b74; border-radius: 10px; padding: 6px 10px; color: #a5f3fc; font-weight: 600; }
            #videoArea { background: #050a12; border: 1px solid #164e63; border-radius: 10px; color: #7dd3fc; font-size: 14px; }
            #fieldLabel { color: #8fb6c7; font-size: 12px; }
            #fieldValue { color: #dff9ff; font-size: 13px; font-weight: 600; }
            #muted { color: #7fa3b3; font-size: 11px; }
            #guideText { color: #cdebf5; font-size: 12px; line-height: 1.4; }
            QTextEdit#logText { background: #050b13; border: 1px solid #163246; border-radius: 8px; color: #bfefff; font-family: Consolas, monospace; font-size: 11px; }
            QPushButton { background: #10324a; color: #d9f6ff; border: 1px solid #1f6f8f; border-radius: 8px; padding: 8px 12px; font-weight: 600; }
            QPushButton:hover { background: #16425f; }
            QPushButton:pressed { background: #0d2a3e; }
            QPushButton:disabled { background: #0d1824; color: #6a8a99; border-color: #163246; }
            QComboBox { background: #0c1a29; color: #dff9ff; border: 1px solid #1f5670; border-radius: 6px; padding: 6px; }
            QComboBox QAbstractItemView { background: #0c1a29; color: #dff9ff; selection-background-color: #16425f; }
            QCheckBox { color: #cdebf5; spacing: 6px; }
            QScrollArea { background: transparent; }
        """)

    def _bind_shortcuts(self) -> None:
        # Fallback shortcuts when window is focused (also work via global hotkeys on Windows).
        QShortcut(QKeySequence("Ctrl+Shift+E"), self, activated=self.toggle_camera)
        QShortcut(QKeySequence("Ctrl+Shift+M"), self, activated=self.toggle_microphone)
        QShortcut(QKeySequence("Ctrl+Shift+P"), self, activated=self.force_pause)
        QShortcut(QKeySequence("Ctrl+Shift+Q"), self, activated=self.close)
        QShortcut(QKeySequence("Ctrl+Shift+X"), self, activated=self.emergency_stop)
        QShortcut(QKeySequence("Ctrl+Shift+K"), self, activated=self.toggle_keyboard_window)

    def _setup_global_hotkeys(self) -> None:
        self.global_hotkeys = GlobalHotkeys(self)
        self.global_hotkeys.toggle_camera.connect(self.toggle_camera)
        self.global_hotkeys.toggle_mic.connect(self.toggle_microphone)
        self.global_hotkeys.pause_controls.connect(self.force_pause)
        self.global_hotkeys.emergency_stop.connect(self.emergency_stop)
        self.global_hotkeys.quit_app.connect(self.close)
        self.global_hotkeys.toggle_keyboard.connect(self.toggle_keyboard_window)
        self.global_hotkeys.registered_changed.connect(self._on_global_hotkeys_state)
        self.global_hotkeys.start()

    def _on_global_hotkeys_state(self, active: bool) -> None:
        self.log("Global keyboard shortcuts active." if active else "Global shortcuts unavailable; using window shortcuts.")

    def _position_preview_window(self) -> None:
        screen = QApplication.primaryScreen()
        if not screen:
            return
        geo = screen.availableGeometry()
        x = geo.x() + geo.width() - self.preview_window.width() - 24
        y = geo.y() + 24
        self.preview_window.move(x, y)

    def _position_keyboard_window(self) -> None:
        self._sync_keyboard_overlay_geometry(force=True)

    def _sync_keyboard_overlay_geometry(self, force: bool = False) -> None:
        """Keep the keyboard overlay locked exactly over the displayed webcam image."""
        if not self.keyboard_window.isVisible() and not force:
            return
        rect = self.preview_window.video_display_global_rect()
        if rect.width() < 80 or rect.height() < 60:
            return
        cur = (self.keyboard_window.x(), self.keyboard_window.y(), self.keyboard_window.width(), self.keyboard_window.height())
        tgt = (rect.x(), rect.y(), rect.width(), rect.height())
        if force or cur != tgt:
            self.keyboard_window.setGeometry(rect)
        # Stay above the preview window's video label without ever activating/focusing.
        now = time.time()
        if self.keyboard_window.isVisible() and now - self._last_kb_raise > 0.25:
            self._last_kb_raise = now
            self.keyboard_window.raise_()

    def _on_preview_geometry_changed(self) -> None:
        if self.keyboard_window.isVisible():
            self._sync_keyboard_overlay_geometry(force=True)

    def _prepare_preview_for_keyboard(self) -> None:
        """Show/size the always-on-top webcam feed to host the transparent overlay below Chrome's bar."""
        self.chk_preview.setChecked(True)
        if self._preview_restore_geom is None:
            self._preview_restore_geom = QRect(self.preview_window.geometry())
        screen = QApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            width = min(880, max(640, int(geo.width() * 0.72)))
            height = min(560, max(360, int((geo.height() - 100) * 0.92)))
            height = min(height, geo.height() - 96)
            width = min(width, geo.width() - 24)
            x = geo.x() + (geo.width() - width) // 2
            # Bottom-aligned so Chrome's tabs & search bar at the top remain fully visible.
            y = geo.y() + geo.height() - height - 6
            self.preview_window.setGeometry(x, y, width, max(240, height))
        self.preview_window.show()
        self.preview_window.raise_()
        if self.preview_window.layout() is not None:
            self.preview_window.layout().activate()

    def _restore_preview_after_keyboard(self) -> None:
        if self._preview_restore_geom is not None:
            geom = self._preview_restore_geom
            self._preview_restore_geom = None
            self.preview_window.setGeometry(geom)

    # ---- On-screen keyboard (direct fingertip + pinch typing on webcam overlay) ----

    def show_keyboard_window(self) -> None:
        if self.keyboard_window.isVisible():
            return
        self._prepare_preview_for_keyboard()
        self.keyboard_window.show()  # WA_ShowWithoutActivating: never takes focus from Chrome
        self._position_keyboard_window()
        self.keyboard_window.raise_()
        self.worker.set_keyboard_open(True)
        self.btn_keyboard.setText("Hide Keyboard (Ctrl+Shift+K)")
        # Once layout settles after preview resize, re-lock geometry exactly.
        QTimer.singleShot(50, self._position_keyboard_window)
        self.log("On-screen keyboard overlaid on webcam. Point at a highlighted key and pinch to type.")

    def hide_keyboard_window(self) -> None:
        if self.keyboard_window.isVisible():
            self.keyboard_window.hide()
        self._restore_preview_after_keyboard()
        self.worker.set_keyboard_open(False)
        self.btn_keyboard.setText("Show Keyboard (Ctrl+Shift+K)")

    def toggle_keyboard_window(self) -> None:
        if self.keyboard_window.isVisible():
            self.hide_keyboard_window()
        else:
            self.show_keyboard_window()

    def on_keyboard_visibility_changed(self, visible: bool) -> None:
        self.worker.set_keyboard_open(bool(visible))
        self.btn_keyboard.setText("Hide Keyboard (Ctrl+Shift+K)" if visible else "Show Keyboard (Ctrl+Shift+K)")
        if visible:
            self._position_keyboard_window()
        else:
            self._restore_preview_after_keyboard()

    def on_keyboard_pinch(self, hand_slot: int, nx: float, ny: float) -> None:
        if not self.keyboard_window.isVisible():
            return
        # Type the key that is highlighted/selected for this hand (with sticky hysteresis),
        # using the pre-curl aim coordinates supplied by the worker.
        sticky = self.keyboard_window._hover_keys.get(hand_slot)
        key_id = self.keyboard_window.resolve_key_at(nx, ny, sticky_key=sticky)
        if key_id:
            self.keyboard_window.press_key(key_id)

    def on_virtual_key(self, key: str) -> None:
        res = self.worker.action_manager.perform("type_key", key=key)
        if res.performed:
            self.log(f"Keyboard typed: {key!r}")
            self.lbl_action.setText(res.message)

    # ---- Custom app targets per gesture ----

    def on_app_target_changed(self, gesture_key: str) -> None:
        combo = self.app_target_combos.get(gesture_key)
        if combo is None:
            return
        app_text = combo.currentText().strip()
        if not app_text:
            return
        try:
            self.config_manager.update_action_app(gesture_key, app_text)
            self.log(f"App for {SUPPORTED_GESTURES.get(gesture_key, gesture_key)} set to: {app_text}")
            self._refresh_guide_text()
        except Exception as exc:
            self.log(f"Invalid app target '{app_text}': {exc}")

    def browse_app_for_gesture(self, gesture_key: str) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            f"Choose program for {SUPPORTED_GESTURES.get(gesture_key, gesture_key)}",
            "",
            "Programs (*.exe *.lnk);;All Files (*)",
        )
        if path:
            # Normalize to Windows backslashes for cleaner display/launch
            clean_path = str(Path(path))
            self.app_target_combos[gesture_key].setCurrentText(clean_path)
            self.on_app_target_changed(gesture_key)

    def _refresh_guide_text(self) -> None:
        lines = []
        for g_key, g_label in SUPPORTED_GESTURES.items():
            action = self.config_manager.get_mapping(g_key)
            if action == "open_app":
                target = self.config_manager.get_action_app(g_key)
                desc = f"Open {target}"
            else:
                desc = SUPPORTED_ACTIONS.get(action, action)
            short_label = (
                g_label.replace("Thumb and index pinch", "Pinch")
                .replace("Index finger pointing", "Index point")
                .replace("Two-finger movement", "Two fingers move")
                .replace("Index finger", "Index")
            )
            lines.append(f"{short_label}: {desc}")
        lines.append("\nActivation: Snap 3 times or Start Camera.")
        self.guide_label.setText("\n".join(lines))

    def _sync_settings_ui_from_config(self) -> None:
        s = self.config_manager.get_settings()
        pairs = [
            ("spin_camera_index", "camera_index"), ("spin_stability", "gesture_stability_frames"),
            ("spin_action_cd", "action_cooldown_seconds"), ("spin_cursor_smooth", "cursor_smoothing"),
            ("spin_click_cd", "click_cooldown_seconds"), ("spin_scroll_sens", "scroll_sensitivity"),
            ("spin_scroll_deadzone", "scroll_tilt_deadzone_deg"), ("spin_scroll_speed", "scroll_speed_gain"),
            ("spin_pinch_enter", "pinch_enter"), ("spin_pinch_release", "pinch_release"),
            ("spin_pinch_aim", "pinch_aim_hold"), ("spin_pinch_frames", "pinch_confirm_frames"),
            ("spin_pinch_cd", "pinch_cooldown_seconds"), ("spin_palm_open", "open_palm_open_seconds"),
            ("spin_palm_close", "open_palm_close_seconds"), ("spin_two_palm_close", "two_palm_close_seconds"),
            ("spin_pinch_palm_delay", "pinch_to_palm_delay"), ("spin_click_recovery", "desk_click_recovery_seconds"),
            ("spin_fist_hold", "desk_fist_hold_seconds"), ("spin_snap_threshold", "snap_threshold"),
            ("spin_snap_min", "snap_min_interval"), ("spin_snap_max", "snap_max_interval"),
        ]
        for name, key in pairs:
            w = getattr(self, name, None)
            if w is not None and key in s:
                w.blockSignals(True)
                try:
                    w.setValue(s[key])
                finally:
                    w.blockSignals(False)
        if hasattr(self, "chk_mirror"):
            self.chk_mirror.blockSignals(True)
            self.chk_mirror.setChecked(bool(s.get("mirror_camera", True)))
            self.chk_mirror.blockSignals(False)

    def show_preview_window(self) -> None:
        self._position_preview_window(); self.preview_window.show(); self.preview_window.raise_(); self.chk_preview.setChecked(True)
    def on_preview_toggled(self, checked: bool) -> None:
        (self.show_preview_window() if checked else self.preview_window.hide())
    def on_mirror_toggled(self, checked: bool) -> None:
        self.config_manager.config.setdefault("settings", {})["mirror_camera"] = bool(checked); self.config_manager.save(); self.log(f"Mirror camera {'enabled' if checked else 'disabled'}.")
    def log(self, message: str) -> None:
        ts = time.strftime("%H:%M:%S"); self.log_text.append(f"[{ts}] {message}")
    def _set_chip(self, label: QLabel, text: str, active: bool) -> None:
        label.setText(text)
        label.setStyleSheet("background:#083344;border:1px solid #22d3ee;border-radius:10px;padding:6px 10px;color:#a5f3fc;font-weight:700;" if active else "background:#0f2233;border:1px solid #1e5b74;border-radius:10px;padding:6px 10px;color:#93aeb8;font-weight:600;")
    def start_camera(self) -> None:
        ok, msg = self.worker.activate()
        if ok:
            self._camera_active = True; self._set_chip(self.chip_cam, "CAM: ON", True); self._set_chip(self.chip_state, "ACTIVE", True)
            self.lbl_mode.setText("Active (camera on)"); self.show_preview_window(); self._notify("GestureOS Activated", "Camera is active. Show gestures in front of the camera.")
        else:
            self.log(msg); QMessageBox.warning(self, "Camera Error", msg)
    def stop_camera(self) -> None:
        self.worker.deactivate(); self._camera_active = False
        self._set_chip(self.chip_cam, "CAM: OFF", False); self._set_chip(self.chip_state, "STANDBY", False)
        self.lbl_mode.setText("Standby"); self.lbl_gesture.setText("None"); self.lbl_action.setText("Camera off"); self.lbl_conf.setText("0%"); self.lbl_fps.setText("0.0")
        self.video_label.setPixmap(QPixmap()); self.video_label.setText("Camera is in standby.\nSnap 3 times or press Start Camera."); self.preview_window.set_inactive()
        self.hide_keyboard_window()
    def toggle_camera(self) -> None:
        self.stop_camera() if self.worker.is_active() else self.start_camera()
    def start_microphone(self) -> None:
        if self.snap_detector.is_running: return
        ok = self.snap_detector.start()
        if ok:
            self._mic_active = True; self._set_chip(self.chip_mic, "MIC: ON", True); self.lbl_audio.setText("Mic: listening for 3 snaps"); self.log("Microphone listening started.")
        else:
            self._mic_active = False; self._set_chip(self.chip_mic, "MIC: OFF", False); self.lbl_audio.setText("Mic unavailable (use Start Camera button)"); self.log("Microphone unavailable. Use manual Start Camera or Ctrl+Shift+E.")
    def stop_microphone(self) -> None:
        self.snap_detector.stop(); self._mic_active = False; self._set_chip(self.chip_mic, "MIC: OFF", False); self.lbl_audio.setText("Mic: off"); self.log("Microphone listening stopped.")
    def toggle_microphone(self) -> None:
        self.stop_microphone() if self.snap_detector.is_running else self.start_microphone()
    def toggle_pause(self) -> None:
        paused = self.worker.toggle_pause(); self.lbl_mode.setText("Paused" if paused else ("Active (camera on)" if self.worker.is_active() else "Standby"))
        self._set_chip(self.chip_state, "PAUSED" if paused else ("ACTIVE" if self.worker.is_active() else "STANDBY"), True if (paused or self.worker.is_active()) else False)
    def force_pause(self) -> None:
        self.worker.set_paused(True); self.lbl_mode.setText("Paused"); self._set_chip(self.chip_state, "PAUSED", True); self.log("Emergency pause: gesture controls paused.")
    def emergency_stop(self) -> None:
        self.worker.set_paused(True); self.stop_camera(); self.stop_microphone(); self.log("Emergency stop: camera and microphone stopped, controls paused."); self._notify("GestureOS Emergency Stop", "Camera/mic stopped and controls paused.")
    def on_snap_count(self, count: int) -> None:
        self.lbl_audio.setText(f"Mic: snap {count}/3 detected"); self.log(f"Snap detected ({count}/3).")
    def on_snap_activate(self) -> None:
        if not self.worker.is_active():
            self.log("Triple snap detected. Activating camera..."); self.start_camera()
        else:
            self.log("Triple snap detected (camera already active).")
    def on_audio_status(self, message: str) -> None:
        if "Listening" in message or "failed" in message.lower() or "unavailable" in message.lower():
            self.lbl_audio.setText(f"Mic: {message}")
    @Slot(object)
    def on_frame(self, frame_bgr: np.ndarray) -> None:
        if frame_bgr is None: return
        pix = _cv_to_qpixmap(frame_bgr)
        scaled = pix.scaled(self.video_label.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self.video_label.setPixmap(scaled)
        if self.chk_preview.isChecked():
            self.preview_window.update_frame(frame_bgr)
    @Slot(dict)
    def on_status(self, status: dict) -> None:
        if "error" in status:
            self.log(str(status["error"])); return
        gesture = status.get("gesture", "None"); action = status.get("action", "None")
        conf = float(status.get("confidence", 0.0)); fps = float(status.get("fps", 0.0))
        active = bool(status.get("active", False)); paused = bool(status.get("paused", False))
        self.lbl_gesture.setText(str(gesture)); self.lbl_action.setText(str(action)); self.lbl_conf.setText(f"{int(conf * 100)}%"); self.lbl_fps.setText(f"{fps:.1f}")
        if paused:
            self.lbl_mode.setText("Paused"); self._set_chip(self.chip_state, "PAUSED", True)
        elif active:
            self.lbl_mode.setText("Active (camera on)"); self._set_chip(self.chip_state, "ACTIVE", True)
        else:
            self.lbl_mode.setText("Standby"); self._set_chip(self.chip_state, "STANDBY", False)
        self.preview_window.update_status(str(gesture), str(action))
        if self.keyboard_window.isVisible():
            self._sync_keyboard_overlay_geometry()
            self.keyboard_window.update_pointers(status.get("kb_pointers", []))
    def on_mapping_changed(self, gesture_key: str, combo: QComboBox) -> None:
        action_key = combo.currentData()
        if not action_key: return
        target_wrap = self.app_target_widgets.get(gesture_key)
        if target_wrap is not None:
            target_wrap.setVisible(str(action_key) == "open_app")
        try:
            app_val = self.app_target_combos[gesture_key].currentText().strip() if str(action_key) == "open_app" else None
            self.config_manager.update_mapping(gesture_key, str(action_key), app=app_val or None)
            self.log(f"Mapping updated: {SUPPORTED_GESTURES.get(gesture_key, gesture_key)} -> {SUPPORTED_ACTIONS.get(str(action_key), str(action_key))}")
            self._refresh_guide_text()
        except Exception as exc:
            self.log(f"Failed to update mapping: {exc}")
    def save_settings(self) -> None:
        for g_key, combo in self.mapping_combos.items():
            action_key = str(combo.currentData())
            app_text = self.app_target_combos[g_key].currentText().strip()
            self.config_manager.config.setdefault("mappings", {})[g_key] = action_key
            if app_text:
                try:
                    self.config_manager.update_action_app(g_key, app_text, save=False)
                except ValueError as exc:
                    self.log(f"Skipped invalid app for {g_key}: {exc}")
        settings = self.config_manager.config.setdefault("settings", {})
        settings["mirror_camera"] = bool(self.chk_mirror.isChecked())
        # Tuning controls (if present)
        def _set_if(name, key, cast=float):
            w = getattr(self, name, None)
            if w is not None:
                settings[key] = cast(w.value())
        _set_if("spin_camera_index", "camera_index", int)
        _set_if("spin_stability", "gesture_stability_frames", int)
        _set_if("spin_action_cd", "action_cooldown_seconds", float)
        _set_if("spin_cursor_smooth", "cursor_smoothing", float)
        _set_if("spin_click_cd", "click_cooldown_seconds", float)
        _set_if("spin_scroll_sens", "scroll_sensitivity", int)
        _set_if("spin_scroll_deadzone", "scroll_tilt_deadzone_deg", float)
        _set_if("spin_scroll_speed", "scroll_speed_gain", float)
        _set_if("spin_pinch_enter", "pinch_enter", float)
        _set_if("spin_pinch_release", "pinch_release", float)
        _set_if("spin_pinch_aim", "pinch_aim_hold", float)
        _set_if("spin_pinch_frames", "pinch_confirm_frames", int)
        _set_if("spin_pinch_cd", "pinch_cooldown_seconds", float)
        _set_if("spin_palm_open", "open_palm_open_seconds", float)
        _set_if("spin_palm_close", "open_palm_close_seconds", float)
        _set_if("spin_two_palm_close", "two_palm_close_seconds", float)
        _set_if("spin_pinch_palm_delay", "pinch_to_palm_delay", float)
        _set_if("spin_click_recovery", "desk_click_recovery_seconds", float)
        _set_if("spin_fist_hold", "desk_fist_hold_seconds", float)
        _set_if("spin_snap_threshold", "snap_threshold", float)
        _set_if("spin_snap_min", "snap_min_interval", float)
        _set_if("spin_snap_max", "snap_max_interval", float)
        # Keep pinch release safely above enter when possible.
        if settings.get("pinch_release", 0.56) <= settings.get("pinch_enter", 0.40):
            settings["pinch_release"] = min(0.99, float(settings.get("pinch_enter", 0.40)) + 0.05)
        self.config_manager.save()
        self._sync_settings_ui_from_config()
        self._refresh_guide_text()
        self.log("Settings saved to config/gestures.json.")
    def _notify(self, title: str, message: str) -> None:
        self.statusBar().showMessage(f"{title}: {message}", 5000); self.log(f"{title}: {message}")
        self._show_toast(title, message)

    def _show_toast(self, title: str, message: str) -> None:
        """Non-blocking floating toast notification (top-center of screen)."""
        if self._toast_widget is not None:
            try:
                self._toast_widget.close()
                self._toast_widget.deleteLater()
            except Exception:
                pass
            self._toast_widget = None

        toast = QWidget(None)
        toast.setWindowFlags(Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool)
        toast.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        layout = QVBoxLayout(toast)
        layout.setContentsMargins(18, 12, 18, 12)
        t = QLabel(title)
        t.setStyleSheet("font-size: 14px; font-weight: 700; color: #67e8f9;")
        m = QLabel(message)
        m.setWordWrap(True)
        m.setStyleSheet("font-size: 12px; color: #d9f6ff;")
        layout.addWidget(t)
        layout.addWidget(m)
        toast.setStyleSheet("background: #0b1c2c; border: 2px solid #22d3ee; border-radius: 12px;")
        toast.adjustSize()

        screen = QApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            x = geo.x() + (geo.width() - toast.width()) // 2
            y = geo.y() + 40
            toast.move(x, y)
        toast.show()
        self._toast_widget = toast
        QTimer.singleShot(2500, lambda: toast.close() if toast is not None else None)

    def closeEvent(self, event) -> None:  # noqa: N802
        try: self.global_hotkeys.stop()
        except Exception: pass
        if self._toast_widget is not None:
            try: self._toast_widget.close()
            except Exception: pass
        try: self.snap_detector.stop()
        except Exception: pass
        try: self.worker.stop()
        except Exception: pass
        try:
            self.worker_thread.quit(); self.worker_thread.wait(2000)
        except Exception: pass
        try: self.preview_window.close()
        except Exception: pass
        try:
            self.keyboard_window.visibility_changed.disconnect()
            self.keyboard_window.hide()
            self.keyboard_window.close()
        except Exception: pass
        super().closeEvent(event)


def run_app(config_path: Path) -> int:
    app = QApplication.instance() or QApplication([])
    app.setApplicationName("GestureOS")
    config_manager = ConfigManager(config_path)
    config_manager.load()
    window = MainWindow(config_manager)
    window.show()
    window.show_preview_window()
    return app.exec()
