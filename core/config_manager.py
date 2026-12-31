"""Configuration loading and validation for GestureOS.

The config file stores UI/settings and gesture-to-action mappings.
Only predefined actions are allowed to keep the app safe.
"""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict

SUPPORTED_ACTIONS = {
    "open_chrome": "Open Google Chrome",
    "toggle_mute": "Mute/Unmute system audio",
    "minimize_all": "Minimize all windows",
    "pause_controls": "Pause/resume gesture controls",
    "media_play_pause": "Play/Pause media",
    "mouse_move": "Move mouse cursor",
    "mouse_click": "Left mouse click",
    "scroll": "Scroll up/down",
    "switch_app": "Switch applications",
    "none": "Do nothing",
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
    "version": 1,
    "settings": {
        "gesture_stability_frames": 6,
        "action_cooldown_seconds": 1.2,
        "cursor_smoothing": 0.35,
        "click_cooldown_seconds": 0.8,
        "scroll_sensitivity": 28,
        "show_camera_preview": True,
        "mirror_camera": True,
        "snap_threshold": 0.18,
        "snap_min_interval": 0.15,
        "snap_max_interval": 0.7,
    },
    "mappings": {
        "thumbs_up": "open_chrome",
        "thumbs_down": "toggle_mute",
        "fist": "minimize_all",
        "open_palm": "pause_controls",
        "peace": "media_play_pause",
        "index_point": "mouse_move",
        "pinch": "mouse_click",
        "two_finger_move": "scroll",
        "three_fingers": "switch_app",
    },
}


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
            # Fall back to a known-good config if file is broken.
            self.config = deepcopy(DEFAULT_CONFIG)
            self.save(self.config)
            return self.config

        self.config = self._merge_and_validate(raw)
        # Persist normalized config so invalid values are repaired.
        self.save(self.config)
        return self.config

    def save(self, config: Dict[str, Any] | None = None) -> None:
        data = config if config is not None else self.config
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        self.config_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def update_mapping(self, gesture: str, action: str) -> None:
        if gesture not in SUPPORTED_GESTURES:
            raise ValueError(f"Unsupported gesture: {gesture}")
        if action not in SUPPORTED_ACTIONS:
            raise ValueError(f"Unsupported action: {action}")
        self.config.setdefault("mappings", {})[gesture] = action
        self.save(self.config)

    def get_mapping(self, gesture: str) -> str:
        return self.config.get("mappings", {}).get(gesture, "none")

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

        raw_mappings = raw.get("mappings", {})
        if isinstance(raw_mappings, dict):
            for gesture in DEFAULT_CONFIG["mappings"]:
                action = raw_mappings.get(gesture, DEFAULT_CONFIG["mappings"][gesture])
                if isinstance(action, str) and action in SUPPORTED_ACTIONS:
                    merged["mappings"][gesture] = action
                else:
                    merged["mappings"][gesture] = DEFAULT_CONFIG["mappings"][gesture]

        # Drop unknown gestures/actions implicitly by only keeping supported keys.
        return merged

    @staticmethod
    def _coerce_setting(key: str, value: Any, default: Any) -> Any:
        try:
            if isinstance(default, bool):
                return bool(value)
            if isinstance(default, int):
                v = int(value)
                if key == "gesture_stability_frames":
                    return max(1, min(v, 30))
                if key == "scroll_sensitivity":
                    return max(5, min(v, 120))
                return v
            if isinstance(default, float):
                v = float(value)
                if key in {"action_cooldown_seconds", "click_cooldown_seconds"}:
                    return max(0.1, min(v, 10.0))
                if key == "cursor_smoothing":
                    return max(0.05, min(v, 1.0))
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
