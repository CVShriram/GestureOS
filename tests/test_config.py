import json
from pathlib import Path

from core.config_manager import ConfigManager, DEFAULT_CONFIG, SUPPORTED_ACTIONS, SUPPORTED_GESTURES


def test_load_creates_default_config(tmp_path: Path):
    cfg_path = tmp_path / "gestures.json"
    mgr = ConfigManager(cfg_path)
    cfg = mgr.load()

    assert cfg_path.exists()
    assert cfg["mappings"]["thumbs_up"] == "open_chrome"
    assert cfg["settings"]["gesture_stability_frames"] >= 1


def test_invalid_action_is_repaired(tmp_path: Path):
    cfg_path = tmp_path / "gestures.json"
    bad = {
        "settings": {"gesture_stability_frames": 9999, "cursor_smoothing": 5},
        "mappings": {"thumbs_up": "rm -rf /", "unknown_gesture": "open_chrome"},
    }
    cfg_path.write_text(json.dumps(bad), encoding="utf-8")

    mgr = ConfigManager(cfg_path)
    cfg = mgr.load()

    # Invalid action falls back to default; unknown gestures are dropped
    assert cfg["mappings"]["thumbs_up"] == DEFAULT_CONFIG["mappings"]["thumbs_up"]
    assert "unknown_gesture" not in cfg["mappings"]
    # Settings clamped
    assert 1 <= cfg["settings"]["gesture_stability_frames"] <= 30
    assert 0.05 <= cfg["settings"]["cursor_smoothing"] <= 1.0


def test_update_mapping_validates(tmp_path: Path):
    mgr = ConfigManager(tmp_path / "gestures.json")
    mgr.load()

    mgr.update_mapping("thumbs_up", "toggle_mute")
    assert mgr.get_mapping("thumbs_up") == "toggle_mute"

    try:
        mgr.update_mapping("thumbs_up", "not_real")
        assert False, "Expected ValueError"
    except ValueError:
        pass

    try:
        mgr.update_mapping("not_a_gesture", "toggle_mute")
        assert False, "Expected ValueError"
    except ValueError:
        pass


def test_supported_maps_cover_defaults():
    for g in DEFAULT_CONFIG["mappings"].keys():
        assert g in SUPPORTED_GESTURES
    for a in DEFAULT_CONFIG["mappings"].values():
        assert a in SUPPORTED_ACTIONS
