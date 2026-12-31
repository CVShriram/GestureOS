import pytest

pytest.importorskip("PySide6")
pytest.importorskip("cv2")

from PySide6.QtWidgets import QApplication

from core.config_manager import ConfigManager
from ui.dashboard import GestureWorker


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


class DummyHand:
    def __init__(self, lx=0.5, ly=0.5):
        self.landmarks = [(0.5, 0.5, 0.0)] * 21
        self.landmarks[8] = (lx, ly, 0.0)
        self.landmarks[12] = (lx, ly + 0.05, 0.0)


def test_gesture_stability_counter(qapp, tmp_path):
    cm = ConfigManager(tmp_path / "cfg.json")
    cm.load()
    w = GestureWorker(cm)

    w._update_stability("thumbs_up")
    assert w._stable_count == 1
    w._update_stability("thumbs_up")
    assert w._stable_count == 2
    w._update_stability("fist")
    assert w._stable_count == 1
    assert w._last_gesture == "fist"


def test_action_cooldown_prevents_repeat(qapp, tmp_path, monkeypatch):
    cm = ConfigManager(tmp_path / "cfg.json")
    cm.load()
    cm.config["settings"]["action_cooldown_seconds"] = 2.0
    w = GestureWorker(cm)

    calls = []

    class Res:
        ok = True
        message = "opened"
        performed = True

    monkeypatch.setattr(w.action_manager, "perform", lambda action, **kw: (calls.append(action) or Res()))

    hand = DummyHand()
    settings = {"action_cooldown_seconds": 2.0}

    w._maybe_execute("thumbs_up", "open_chrome", settings, now=100.0, hand=hand, frame=None)
    w._maybe_execute("thumbs_up", "open_chrome", settings, now=100.5, hand=hand, frame=None)
    w._maybe_execute("thumbs_up", "open_chrome", settings, now=101.0, hand=hand, frame=None)
    assert len(calls) == 1

    # After cooldown, should execute again
    w._maybe_execute("thumbs_up", "open_chrome", settings, now=103.0, hand=hand, frame=None)
    assert len(calls) == 2


def test_pause_stops_non_pause_actions(qapp, tmp_path, monkeypatch):
    cm = ConfigManager(tmp_path / "cfg.json")
    cm.load()
    w = GestureWorker(cm)
    w.set_paused(True)
    # ActionManager itself blocks non-pause actions when paused
    res = w.action_manager.perform("open_chrome")
    assert res.performed is False
