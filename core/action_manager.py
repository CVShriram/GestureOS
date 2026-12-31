"""Executes safe, predefined desktop actions for GestureOS.

No arbitrary shell commands are executed from config or gestures.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

try:
    import pyautogui
except Exception:  # pragma: no cover - allows non-GUI test environments
    pyautogui = None


@dataclass
class ActionResult:
    ok: bool
    message: str
    performed: bool = False


class ActionManager:
    def __init__(self, logger: Optional[Callable[[str], None]] = None) -> None:
        self.log = logger or (lambda msg: None)
        self.controls_paused = False
        self._last_switch_time = 0.0
        if pyautogui is not None:
            pyautogui.FAILSAFE = True  # Move mouse to top-left corner to emergency-stop PyAutoGUI.
            pyautogui.PAUSE = 0.01

    def perform(self, action: str, **kwargs) -> ActionResult:
        """Perform a named action. Returns ActionResult for UI feedback."""
        if action in (None, "", "none"):
            return ActionResult(True, "No action", performed=False)

        # While paused, only allow unpausing.
        if self.controls_paused and action != "pause_controls":
            return ActionResult(True, "Controls paused", performed=False)

        handlers = {
            "open_chrome": self._open_chrome,
            "toggle_mute": self._toggle_mute,
            "minimize_all": self._minimize_all,
            "pause_controls": self._toggle_pause,
            "media_play_pause": self._media_play_pause,
            "mouse_move": self._mouse_move,
            "mouse_click": self._mouse_click,
            "scroll": self._scroll,
            "switch_app": self._switch_app,
        }

        handler = handlers.get(action)
        if handler is None:
            return ActionResult(False, f"Unsupported action: {action}", performed=False)

        try:
            return handler(**kwargs)
        except Exception as exc:
            # Handle PyAutoGUI fail-safe without requiring pyautogui at import time.
            if pyautogui is not None and isinstance(exc, getattr(pyautogui, "FailSafeException", Exception)):
                self.controls_paused = True
                return ActionResult(False, "PyAutoGUI fail-safe triggered (mouse to corner). Controls paused.", False)
            if exc.__class__.__name__ == "FailSafeException":
                self.controls_paused = True
                return ActionResult(False, "PyAutoGUI fail-safe triggered (mouse to corner). Controls paused.", False)
            return ActionResult(False, f"Action '{action}' failed: {exc}", False)

    # ---- Actions ----

    def _open_chrome(self, **_: object) -> ActionResult:
        local_appdata = os.environ.get("LOCALAPPDATA", "")
        candidates = [
            shutil.which("chrome"),
            shutil.which("google-chrome"),
            shutil.which("chrome.exe"),
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            str(Path(local_appdata) / "Google" / "Chrome" / "Application" / "chrome.exe") if local_appdata else None,
        ]
        for path in candidates:
            if path and Path(path).exists():
                subprocess.Popen([path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return ActionResult(True, "Opened Google Chrome", True)

        # Fallback: open default browser to Google. This still satisfies "open browser" usefully.
        webbrowser.open("https://www.google.com")
        return ActionResult(True, "Chrome not found; opened default browser", True)

    def _toggle_mute(self, **_: object) -> ActionResult:
        # Prefer Windows Core Audio via pycaw.
        if sys.platform.startswith("win"):
            try:
                from ctypes import POINTER, cast

                from comtypes import CLSCTX_ALL
                from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

                devices = AudioUtilities.GetSpeakers()
                interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
                volume = cast(interface, POINTER(IAudioEndpointVolume))
                is_muted = bool(volume.GetMute())
                volume.SetMute(0 if is_muted else 1, None)
                return ActionResult(True, "Unmuted audio" if is_muted else "Muted audio", True)
            except Exception:
                # Fallback to media key if pycaw isn't available.
                pyautogui.press("volumemute")
                return ActionResult(True, "Toggled mute (media key fallback)", True)

        # Non-Windows fallback (not primary target, but safe).
        pyautogui.press("volumemute")
        return ActionResult(True, "Toggled mute", True)

    def _minimize_all(self, **_: object) -> ActionResult:
        if sys.platform.startswith("win"):
            pyautogui.hotkey("win", "d")
        else:
            pyautogui.hotkey("command", "m")
        return ActionResult(True, "Minimized/restored desktop", True)

    def _toggle_pause(self, **_: object) -> ActionResult:
        self.controls_paused = not self.controls_paused
        return ActionResult(True, "Paused gesture controls" if self.controls_paused else "Resumed gesture controls", True)

    def set_paused(self, paused: bool) -> None:
        self.controls_paused = bool(paused)

    def _media_play_pause(self, **_: object) -> ActionResult:
        pyautogui.press("playpause")
        return ActionResult(True, "Media play/pause", True)

    def _mouse_move(self, x: Optional[int] = None, y: Optional[int] = None, **_: object) -> ActionResult:
        if x is None or y is None:
            return ActionResult(False, "Mouse move missing coordinates", False)
        screen_w, screen_h = pyautogui.size()
        x = max(0, min(int(x), screen_w - 1))
        y = max(0, min(int(y), screen_h - 1))
        pyautogui.moveTo(x, y, _pause=False)
        return ActionResult(True, f"Cursor moved ({x}, {y})", True)

    def _mouse_click(self, **_: object) -> ActionResult:
        pyautogui.click()
        return ActionResult(True, "Left click", True)

    def _scroll(self, amount: int = 0, **_: object) -> ActionResult:
        amount = int(amount)
        if amount == 0:
            return ActionResult(True, "No scroll", False)
        # pyautogui.scroll uses positive for up, negative for down on Windows.
        pyautogui.scroll(amount)
        direction = "up" if amount > 0 else "down"
        return ActionResult(True, f"Scrolled {direction}", True)

    def _switch_app(self, **_: object) -> ActionResult:
        # Small guard to avoid rapid alt-tab storms.
        now = time.time()
        if now - self._last_switch_time < 0.8:
            return ActionResult(True, "Switch app cooldown", False)
        self._last_switch_time = now
        if sys.platform.startswith("win"):
            pyautogui.hotkey("alt", "tab")
        else:
            pyautogui.hotkey("command", "tab")
        return ActionResult(True, "Switched application", True)
