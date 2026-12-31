"""Global Windows hotkeys for GestureOS (works even when another window is focused).

Uses Win32 RegisterHotKey via ctypes — no extra dependencies required.
"""

from __future__ import annotations

import ctypes
import time
from typing import Optional

from PySide6.QtCore import QThread, Signal

user32 = ctypes.windll.user32 if hasattr(ctypes, "windll") else None

# Modifiers
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000

WM_HOTKEY = 0x0312

# Virtual key codes
VK_E = 0x45
VK_M = 0x4D
VK_P = 0x50
VK_X = 0x58
VK_Q = 0x51
VK_K = 0x4B

# Hotkey IDs
HK_TOGGLE_CAMERA = 1
HK_TOGGLE_MIC = 2
HK_PAUSE = 3
HK_EMERGENCY_STOP = 4
HK_QUIT = 5
HK_TOGGLE_KEYBOARD = 6


class _MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", ctypes.c_void_p),
        ("message", ctypes.c_uint),
        ("wParam", ctypes.c_void_p),
        ("lParam", ctypes.c_void_p),
        ("time", ctypes.c_ulong),
        ("pt_x", ctypes.c_long),
        ("pt_y", ctypes.c_long),
    ]


class GlobalHotkeys(QThread):
    """Runs a small Win32 message loop to receive global hotkey events."""

    toggle_camera = Signal()
    toggle_mic = Signal()
    pause_controls = Signal()
    emergency_stop = Signal()
    quit_app = Signal()
    toggle_keyboard = Signal()
    registered_changed = Signal(bool)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._running = False
        self._registered_any = False

    def run(self) -> None:  # noqa: C901
        if user32 is None:
            self.registered_changed.emit(False)
            return

        self._running = True
        bindings = [
            (HK_TOGGLE_CAMERA, VK_E),
            (HK_TOGGLE_MIC, VK_M),
            (HK_PAUSE, VK_P),
            (HK_EMERGENCY_STOP, VK_X),
            (HK_QUIT, VK_Q),
            (HK_TOGGLE_KEYBOARD, VK_K),
        ]
        registered_ids = []
        modifiers = MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT

        for hk_id, vk in bindings:
            ok = user32.RegisterHotKey(None, hk_id, modifiers, vk)
            if ok:
                registered_ids.append(hk_id)

        self._registered_any = len(registered_ids) > 0
        self.registered_changed.emit(self._registered_any)

        msg = _MSG()
        try:
            while self._running:
                # PM_REMOVE = 1
                while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                    if msg.message == WM_HOTKEY:
                        hk_id = int(msg.wParam)
                        if hk_id == HK_TOGGLE_CAMERA:
                            self.toggle_camera.emit()
                        elif hk_id == HK_TOGGLE_MIC:
                            self.toggle_mic.emit()
                        elif hk_id == HK_PAUSE:
                            self.pause_controls.emit()
                        elif hk_id == HK_EMERGENCY_STOP:
                            self.emergency_stop.emit()
                        elif hk_id == HK_QUIT:
                            self.quit_app.emit()
                        elif hk_id == HK_TOGGLE_KEYBOARD:
                            self.toggle_keyboard.emit()
                    else:
                        # Let Windows translate/dispatch non-hotkey messages for this thread.
                        user32.TranslateMessage(ctypes.byref(msg))
                        user32.DispatchMessageW(ctypes.byref(msg))
                time.sleep(0.03)
        finally:
            for hk_id in registered_ids:
                user32.UnregisterHotKey(None, hk_id)
            self.registered_changed.emit(False)

    def stop(self) -> None:
        self._running = False
        if self.isRunning():
            self.wait(2000)
