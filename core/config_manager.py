"""Configuration loading and validation for GestureOS.

Stores UI settings, gesture-to-action mappings, and per-gesture action arguments
(such as which app to open). Only actions from SUPPORTED_ACTIONS are allowed.
"""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, Optional

SUPPORTED_ACTIONS = {
    "open_app": "Open custom app (pick target ->)",
    "open_chrome": "Open Google Chrome",
    "open_opencode": "Open OpenCode",
    "open_spotify": "Open Spotify",
    "toggle_mute": "Mute/Unmute system audio",
    "minimize_all": "Minimize all windows",
    "pause_controls": "Pause/resume gesture controls",
    "toggle_keyboard": "Open/close on-screen keyboard",
    "media_play_pause": "Play/Pause media",
    "mouse_move": "Move mouse cursor",
    "mouse_click": "Left mouse click",
    "scroll": "Scroll up/down",
    "switch_app": "Switch applications",
    "none": "Do nothing (disable gesture)",
}

SUPPORTED_GESTURES = {
    "thumbs_up": "Thumbs up",
    "thumbs_down": "Thumbs down",
    "fist": "Closed fist",
    "open_palm": "Open palm",
    "peace": "Peace sign",
    "index_point": "Index finger pointing",
    "pinch": "Thumb and index pinch",
    "two_finger_move": "Two-finger movement",
    "three_fingers": "Three fingers",
}

DEFAULT_CONFIG: Dict[str, Any] = {
    "version": 2,
    "settings": {
        "camera_index": 0,
        "gesture_stability_frames": 6,
        "action_cooldown_seconds": 1.2,
        "cursor_smoothing": 0.35,
        "click_cooldown_seconds": 0.8,
        "scroll_sensitivity": 28,
        "scroll_tilt_deadzone_deg": 10.0,
        "scroll_speed_gain": 2.4,
        "pinch_enter": 0.40,
        "pinch_release": 0.56,
        "pinch_aim_hold": 0.50,
        "pinch_confirm_frames": 2,
        "pinch_cooldown_seconds": 0.35,
        "open_palm_open_seconds": 0.20,
        "open_palm_close_seconds": 1.0,
        "two_palm_close_seconds": 0.35,
        "pinch_to_palm_delay": 0.20,
        "desk_click_recovery_seconds": 2.5,
        "desk_fist_hold_seconds": 1.0,
        "show_camera_preview": True,
        "mirror_camera": True,
        "snap_threshold": 0.18,
        "snap_min_interval": 0.15,
        "snap_max_interval": 0.7,
    },
    "mappings": {
        "thumbs_up": "open_app",
        "thumbs_down": "toggle_mute",
        "fist": "minimize_all",
        "open_palm": "toggle_keyboard",
        "peace": "open_app",
        "index_point": "mouse_move",
        "pinch": "mouse_click",
        "two_finger_move": "scroll",
        "three_fingers": "switch_app",
    },
    # Per-gesture extra arguments (used by "open_app").
    "action_args": {
        "thumbs_up": {"app": "chrome"},
        "thumbs_down": {"app": "chrome"},
        "peace": {"app": "spotify"},
    },
}

_FORBIDDEN_APP_CHARS = set("&|;<>^`\r\n\x00")


def _sanitize_app_target(value: Any, default: str = "chrome") -> str:
    if not isinstance(value, str):
        return default
    cleaned = value.strip()[:260]
    if not cleaned or any(ch in _FORBIDDEN_APP_CHARS for ch in cleaned):
        return default
    return cleaned


class ConfigManager:
    def __init__(self, config_path: Path) -> None:
        self.config_path = Path(config_path)
        self.config = deepcopy(DEFAULT_CONFIG)

    def load(self) -> Dict[str, Any]:
        if not self.config_path.exists():
            self.save(DEFAULT_CONFIG)
            self.config = deepcopy(DEFAULT_CONFIG)
            return self.config

        try:
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
        except Exception:
            self.config = deepcopy(DEFAULT_CONFIG)
            self.save(self.config)
            return self.config

        self.config = self._merge_and_validate(raw)
        # Persist normalized config so invalid values are repaired / migrated.
        self.save(self.config)
        return self.config

    def save(self, config: Dict[str, Any] | None = None) -> None:
        data = config if config is not None else self.config
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        self.config_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def update_mapping(self, gesture: str, action: str, app: Optional[str] = None) -> None:
        if gesture not in SUPPORTED_GESTURES:
            raise ValueError(f"Unsupported gesture: {gesture}")
        if action not in SUPPORTED_ACTIONS:
            raise ValueError(f"Unsupported action: {action}")
        self.config.setdefault("mappings", {})[gesture] = action
        if app is not None:
            self.update_action_app(gesture, app, save=False)
        self.save(self.config)

    def update_action_app(self, gesture: str, app: str, save: bool = True) -> None:
        if gesture not in SUPPORTED_GESTURES:
            raise ValueError(f"Unsupported gesture: {gesture}")
        cleaned = _sanitize_app_target(app, "")
        if not cleaned:
            raise ValueError("App target cannot be empty or contain shell characters (& | ; < > etc.).")
        args = self.config.setdefault("action_args", {})
        args.setdefault(gesture, {})["app"] = cleaned
        if save:
            self.save(self.config)

    def get_mapping(self, gesture: str) -> str:
        return self.config.get("mappings", {}).get(gesture, "none")

    def get_action_app(self, gesture: str) -> str:
        return (
            self.config.get("action_args", {})
            .get(gesture, {})
            .get("app", DEFAULT_CONFIG["action_args"].get(gesture, {}).get("app", "chrome"))
        )

    def get_settings(self) -> Dict[str, Any]:
        return deepcopy(self.config.get("settings", {}))

    def _merge_and_validate(self, raw: Dict[str, Any]) -> Dict[str, Any]:
        merged = deepcopy(DEFAULT_CONFIG)
        if not isinstance(raw, dict):
            return merged

        raw_settings = raw.get("settings", {})
        if isinstance(raw_settings, dict):
            for key, default_value in DEFAULT_CONFIG["settings"].items():
                value = raw_settings.get(key, default_value)
                merged["settings"][key] = self._coerce_setting(key, value, default_value)

        raw_version = raw.get("version", 1)
        is_legacy = not isinstance(raw_version, int) or raw_version < 2

        raw_mappings = raw.get("mappings", {})
        raw_args = raw.get("action_args", {}) if isinstance(raw.get("action_args", {}), dict) else {}

        for gesture, default_action in DEFAULT_CONFIG["mappings"].items():
            action = raw_mappings.get(gesture, default_action) if isinstance(raw_mappings, dict) else default_action
            if not (isinstance(action, str) and action in SUPPORTED_ACTIONS):
                action = default_action

            # Migrate version-1 defaults to the new customizable/keyboard defaults.
            if is_legacy:
                if gesture == "open_palm" and action == "pause_controls":
                    action = "toggle_keyboard"
                elif gesture == "peace" and action == "media_play_pause":
                    action = "open_app"
                    raw_args.setdefault("peace", {})["app"] = "spotify"
                elif gesture == "thumbs_up" and action == "open_chrome":
                    action = "open_app"
                    raw_args.setdefault("thumbs_up", {})["app"] = "chrome"

            merged["mappings"][gesture] = action

            default_app = DEFAULT_CONFIG["action_args"].get(gesture, {}).get("app", "chrome")
            g_args = raw_args.get(gesture, {}) if isinstance(raw_args, dict) else {}
            app_val = g_args.get("app", default_app) if isinstance(g_args, dict) else default_app
            merged["action_args"].setdefault(gesture, {})["app"] = _sanitize_app_target(app_val, default_app)

        merged["version"] = 2
        return merged

    @staticmethod
    def _coerce_setting(key: str, value: Any, default: Any) -> Any:
        try:
            if isinstance(default, bool):
                return bool(value)
            if isinstance(default, int):
                v = int(value)
                if key == "camera_index":
                    return max(0, min(v, 10))
                if key == "gesture_stability_frames":
                    return max(1, min(v, 30))
                if key == "pinch_confirm_frames":
                    return max(1, min(v, 10))
                if key == "scroll_sensitivity":
                    return max(5, min(v, 120))
                return v
            if isinstance(default, float):
                v = float(value)
                if key in {"action_cooldown_seconds", "click_cooldown_seconds", "desk_click_recovery_seconds", "desk_fist_hold_seconds", "open_palm_open_seconds", "open_palm_close_seconds", "two_palm_close_seconds", "pinch_cooldown_seconds", "pinch_to_palm_delay"}:
                    return max(0.05, min(v, 10.0))
                if key == "cursor_smoothing":
                    return max(0.05, min(v, 1.0))
                if key in {"pinch_enter", "pinch_release", "pinch_aim_hold"}:
                    return max(0.10, min(v, 0.99))
                if key == "scroll_tilt_deadzone_deg":
                    return max(0.0, min(v, 45.0))
                if key == "scroll_speed_gain":
                    return max(0.2, min(v, 20.0))
                if key == "snap_threshold":
                    return max(0.02, min(v, 1.0))
                if key == "snap_min_interval":
                    return max(0.05, min(v, 2.0))
                if key == "snap_max_interval":
                    return max(0.2, min(v, 4.0))
                return v
        except Exception:
            return default
        return default
