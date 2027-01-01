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


def _desk_lm(ix=0.5, iy=0.4, pd=0.8):
    """21 landmarks where pinch_distance(lm) == pd and index tip is at (ix, iy)."""
    lm = [(0.5, 0.8, 0.0)] * 21
    lm[5] = (0.42, 0.60, 0.0)
    lm[17] = (0.64, 0.64, 0.0)
    palm_w = ((0.42 - 0.64) ** 2 + (0.60 - 0.64) ** 2) ** 0.5
    lm[8] = (ix, iy, 0.0)
    lm[4] = (ix, iy + pd * palm_w, 0.0)
    return lm


class _FakeHand:
    def __init__(self, lm):
        self.landmarks = lm


def _run_desktop_frames(w, monkeypatch, calls, frames, t_start):
    """Drive _handle_desktop_mode like run_loop (stability + mapping + settings)."""
    from core.action_manager import ActionResult

    class Res(ActionResult):
        pass

    monkeypatch.setattr(
        w.action_manager,
        "perform",
        lambda action, **kw: (calls.append(action) or ActionResult(True, action, True)),
    )
    mapping = w.config_manager.config["mappings"]
    settings = w.config_manager.get_settings()
    t = t_start
    for gesture_name, lm, dt in frames:
        t += dt
        w._update_stability(gesture_name)
        stable = w._stable_count >= int(settings.get("gesture_stability_frames", 6))
        action_name = mapping.get(gesture_name, "none")
        w._handle_desktop_mode(_FakeHand(lm), gesture_name, action_name, mapping, settings, t, stable, None)
    return t


def test_desktop_pinch_clicks_once_and_never_minimizes_or_opens_keyboard(qapp, tmp_path, monkeypatch):
    cm = ConfigManager(tmp_path / "cfg.json")
    cm.load()
    w = GestureWorker(cm)

    calls = []
    toggles = []
    w.keyboard_toggle_requested.connect(lambda: toggles.append(1))
    dt = 0.033

    # 1. Aim with index finger (thumb away from index).
    t = _run_desktop_frames(w, monkeypatch, calls, [("index_point", _desk_lm(pd=0.85), dt) for _ in range(10)], 1000.0)
    assert calls.count("mouse_move") > 0
    assert "mouse_click" not in calls
    assert "minimize_all" not in calls

    # 2. Converge to pinch, even if recognizer briefly flickers to `fist` on half-curled frames.
    converge = [
        ("index_point", _desk_lm(pd=0.48), dt),
        ("fist", _desk_lm(pd=0.40), dt),
        ("fist", _desk_lm(pd=0.30), dt),
        ("pinch", _desk_lm(pd=0.22), dt),
        ("pinch", _desk_lm(pd=0.12), dt),
    ]
    t = _run_desktop_frames(w, monkeypatch, calls, converge, t)
    assert calls.count("mouse_click") == 1
    assert "minimize_all" not in calls, "Pinching must never minimize all windows"

    # 3. Holding the pinch must NOT machine-gun clicks.
    t = _run_desktop_frames(w, monkeypatch, calls, [("pinch", _desk_lm(pd=0.12), dt) for _ in range(25)], t)
    assert calls.count("mouse_click") == 1

    # 4. After clicking, show a clean open palm -> opens keyboard (desired flow: click search bar, palm, type).
    # First palm is held long enough to open keyboard once.
    t = _run_desktop_frames(w, monkeypatch, calls, [("open_palm", _desk_lm(pd=0.95), dt) for _ in range(25)], t)
    assert len(toggles) == 1, "Open palm after clicking should open keyboard for typing"
    assert calls.count("mouse_click") == 1
    # Simulate keyboard being closed by a two-palm gesture (palm-close latch active while palms are up).
    w._palm_close_latch = True
    w._open_palm_desktop_since = None
    t = _run_desktop_frames(w, monkeypatch, calls, [("open_palm", _desk_lm(pd=0.95), dt) for _ in range(20)], t)
    assert len(toggles) == 1, "Keeping palms raised after palm-close must not reopen keyboard"
    # Lower hands / show non-palm pose, then point and pinch again.
    t = _run_desktop_frames(w, monkeypatch, calls, [("index_point", _desk_lm(pd=0.85), dt) for _ in range(8)], t)

    # 5. Brief fist after releasing a click must not minimize all.
    t = _run_desktop_frames(w, monkeypatch, calls, [("fist", _desk_lm(pd=0.65), dt) for _ in range(10)], t)
    assert "minimize_all" not in calls

    # 6. Release + re-pinch gives a clean second click.
    t = _run_desktop_frames(w, monkeypatch, calls, [("index_point", _desk_lm(pd=0.85), dt) for _ in range(5)], t)
    t = _run_desktop_frames(
        w, monkeypatch, calls,
        [("pinch", _desk_lm(pd=0.15), dt) for _ in range(4)] + [("index_point", _desk_lm(pd=0.85), dt) for _ in range(5)],
        t,
    )
    assert calls.count("mouse_click") == 2
    assert "minimize_all" not in calls
    assert len(toggles) == 1


def test_desktop_deliberate_open_palm_hold_toggles_keyboard_with_release(qapp, tmp_path, monkeypatch):
    cm = ConfigManager(tmp_path / "cfg.json")
    cm.load()
    w = GestureWorker(cm)
    calls = []
    toggles = []
    w.keyboard_toggle_requested.connect(lambda: toggles.append(1))
    dt = 0.033
    palm = _desk_lm(pd=0.95)

    # Deliberate steady open palm (clean hold) opens keyboard once.
    t = _run_desktop_frames(w, monkeypatch, calls, [("open_palm", palm, dt) for _ in range(20)], 1000.0)
    assert len(toggles) == 1
    w.set_keyboard_open(True)

    # Simulate keyboard being closed by a palm/two-palm gesture: worker latches closed while palms
    # are still raised so it cannot instantly reopen.
    w.set_keyboard_open(False)
    w._palm_close_latch = True
    w._open_palm_desktop_since = None
    w._last_executed_gesture = "open_palm"
    w._last_action_time["toggle_keyboard"] = t
    t = _run_desktop_frames(w, monkeypatch, calls, [("open_palm", palm, dt) for _ in range(70)], t)
    assert len(toggles) == 1, "Continuing to hold the same palm after closing must not reopen keyboard"

    # Lower hands / point away, wait past toggle cooldown, then show palm again -> reopens.
    t = _run_desktop_frames(w, monkeypatch, calls, [("index_point", _desk_lm(pd=0.85), dt) for _ in range(8)], t)
    t = _run_desktop_frames(w, monkeypatch, calls, [("none", _desk_lm(pd=0.85), dt) for _ in range(50)], t)
    t = _run_desktop_frames(w, monkeypatch, calls, [("open_palm", palm, dt) for _ in range(20)], t)
    assert len(toggles) == 2


def test_desktop_clean_fist_hold_still_works_but_never_near_pinch(qapp, tmp_path, monkeypatch):
    cm = ConfigManager(tmp_path / "cfg.json")
    cm.load()
    w = GestureWorker(cm)
    calls = []
    dt = 0.033

    # Short fist (0.25s) never minimizes.
    t = _run_desktop_frames(w, monkeypatch, calls, [("fist", _desk_lm(pd=0.7), dt) for _ in range(8)], 1000.0)
    assert "minimize_all" not in calls

    # Clean fist held for >= 1.0s (away from pinch) still performs minimize_all once.
    t = _run_desktop_frames(w, monkeypatch, calls, [("fist", _desk_lm(pd=0.7), dt) for _ in range(36)], t)
    assert calls.count("minimize_all") == 1


def test_run_loop_desktop_point_pinch_clicks_and_never_minimizes_or_opens_keyboard(qapp, tmp_path, monkeypatch):
    import time as _t
    import numpy as np
    from PySide6.QtWidgets import QApplication
    from core.action_manager import ActionResult
    from core.hand_tracker import HandData
    from tests.test_keyboard import _hand_at
    from ui.dashboard import MainWindow

    monkeypatch.setattr("ui.dashboard.QMessageBox.warning", staticmethod(lambda *a, **k: None))
    cm = ConfigManager(tmp_path / "gestures.json")
    cm.load()
    win = MainWindow(cm)
    w = win.worker
    # Shorten recovery slightly so the real-time thread test finishes quickly.
    w.DESK_CLICK_RECOVERY_SECONDS = 1.0

    actions = []

    def fake_perform(action, **kw):
        actions.append((action, kw))
        return ActionResult(True, action, True)

    monkeypatch.setattr(w.action_manager, "perform", fake_perform)

    # (mode, nx, ny, count)
    script = [
        ("point", 0.50, 0.45, 12),    # aim over target
        ("approach", 0.50, 0.45, 2),  # converge
        ("pinch", 0.50, 0.45, 10),    # click once and hold
        ("point", 0.35, 0.50, 20),    # move away (no palm) to clear post-click state
        ("point", 0.35, 0.50, 35),    # point past recovery window
        ("pinch", 0.35, 0.50, 6),     # second deliberate pinch
        ("point", 0.35, 0.50, 60),    # point past recovery/cooldown
        ("palm", 0.50, 0.45, 20),     # fresh deliberate open palm -> keyboard opens
    ]
    flat = [(mode, nx, ny) for (mode, nx, ny, n) in script for _ in range(n)]
    state = {"i": 0, "done": False}

    def scripted_process(_frame):
        i = state["i"]
        if i >= len(flat):
            return []
        mode, nx, ny = flat[i]
        state["i"] = i + 1
        return [_hand_at(nx, ny, mode)]

    fake_cam = type("FakeCam", (), {})()
    fake_cam.start = lambda: True
    fake_cam.stop = lambda: None
    fake_cam.is_running = lambda: True

    def fake_read():
        _t.sleep(0.025)
        if state["i"] >= len(flat):
            state["done"] = True
        return True, np.zeros((540, 960, 3), dtype=np.uint8)

    fake_cam.read = fake_read
    w.camera = fake_cam
    monkeypatch.setattr(w.tracker, "process", scripted_process)
    monkeypatch.setattr(w.tracker, "draw", lambda frame, hands: frame)

    try:
        win.show()
        QApplication.processEvents()
        assert w.activate()[0] is True

        deadline = _t.time() + 40.0
        while not state["done"] and _t.time() < deadline:
            QApplication.processEvents()
            _t.sleep(0.01)
        w.deactivate()
        for _ in range(30):
            QApplication.processEvents()
            _t.sleep(0.01)

        assert state["done"], f"Script did not finish ({state['i']}/{len(flat)})"
        clicked = [1 for a, _ in actions if a == "mouse_click"]
        minimized = [1 for a, _ in actions if a == "minimize_all"]
        moved = [1 for a, _ in actions if a == "mouse_move"]

        assert len(clicked) == 2, f"Expected exactly 2 clicks (one per pinch), got {len(clicked)}: {actions}"
        assert minimized == [], "Desktop pinching must never trigger minimize_all"
        assert len(moved) > 5, "Index pointing should move cursor without waiting 6 stability frames"
        assert len(clicked) == 2, f"Expected exactly 2 clicks (one per pinch), got {len(clicked)}: {actions}"
        assert minimized == [], "Desktop pinching must never trigger minimize_all"
        assert len(moved) > 5, "Index pointing should move cursor without waiting 6 stability frames"
        assert w.is_keyboard_open() is True
        assert win.keyboard_window.isVisible() is True
    finally:
        win.hide_keyboard_window()
        win.close()
        for _ in range(20):
            QApplication.processEvents()
            _t.sleep(0.01)
        w.tracker.close()
