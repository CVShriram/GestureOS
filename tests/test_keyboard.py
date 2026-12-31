import pytest

pytest.importorskip("PySide6")
pytest.importorskip("cv2")

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from core.config_manager import ConfigManager
from core.hand_tracker import HandData
from ui.dashboard import GestureWorker, MainWindow
from ui.keyboard import KEY_ROWS, OnScreenKeyboard


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def _pump(ms=100):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def test_every_key_hit_test_matches_normalized_center(qapp):
    kb = OnScreenKeyboard()
    kb.resize(1000, 290)
    kb.show()
    _pump(80)
    try:
        for row in KEY_ROWS:
            for key_id, _label, _span in row:
                center = kb.button_center_normalized(key_id)
                assert center is not None
                nx, ny = center
                assert 0.0 <= nx <= 1.0 and 0.0 <= ny <= 1.0
                assert kb.key_at_normalized(nx, ny) == key_id, f"Missed key {key_id} at {center}"
        # Outside bounds returns None
        assert kb.key_at_normalized(-0.1, 0.5) is None
        assert kb.key_at_normalized(1.2, 0.5) is None
    finally:
        kb.close()


def test_keyboard_shift_caps_and_special_keys(qapp):
    kb = OnScreenKeyboard()
    emitted = []
    kb.type_requested.connect(lambda k: emitted.append(k))
    hidden = []
    kb.hide_requested.connect(lambda: hidden.append(True))

    kb.press_key("h")
    kb.press_key("SHIFT")
    kb.press_key("i")
    kb.press_key("SPACE")
    kb.press_key("BACKSPACE")
    kb.press_key("CAPS")
    kb.press_key("a")

    assert emitted == ["h", "I", "SPACE", "BACKSPACE", "A"]
    # Shift auto-reset after typing one letter, Caps stayed on for 'a'
    assert kb._shift is False and kb._caps is True

    kb.press_key("HIDE")
    assert hidden == [True]


def test_two_hand_pointers_highlight_different_keys(qapp):
    kb = OnScreenKeyboard()
    kb.resize(1000, 290)
    kb.show()
    _pump(80)
    try:
        ax, ay = kb.button_center_normalized("a")
        lx, ly = kb.button_center_normalized("l")
        kb.update_pointers([(0, ax, ay, False), (1, lx, ly, True)])
        assert kb._hover_keys[0] == "a"
        assert kb._hover_keys[1] == "l"
        assert kb.dot1.isVisible() and kb.dot2.isVisible()

        kb.clear_pointers()
        assert not kb.dot1.isVisible() and not kb.dot2.isVisible()
    finally:
        kb.close()


def _typing_hand(ix, iy, is_pinch):
    lm = [(0.5, 0.8, 0.0)] * 21
    lm[0] = (0.5, 0.8, 0.0)
    lm[2] = (0.38, 0.66, 0.0)
    lm[5] = (0.42, 0.60, 0.0)
    lm[17] = (0.64, 0.64, 0.0)
    lm[8] = (ix, iy, 0.0)
    if is_pinch:
        lm[4] = (ix + 0.008, iy + 0.008, 0.0)
    else:
        lm[4] = (ix - 0.15, iy + 0.14, 0.0)
    return HandData(label="Right", score=0.99, landmarks=lm, pixels=[], bbox=(0, 0, 10, 10))


def test_worker_two_hand_pinch_latch_is_independent(qapp, tmp_path):
    cm = ConfigManager(tmp_path / "cfg.json")
    cm.load()
    w = GestureWorker(cm)
    try:
        events = []
        w.keyboard_key_pinch.connect(lambda slot, nx, ny: events.append((slot, nx, ny)))
        settings = {"cursor_smoothing": 1.0}  # 1.0 -> exact aim without smoothing lag for test

        # Hand 1 pinches over left area, Hand 2 pinches over right area at same time.
        h1 = _typing_hand(0.30, 0.50, is_pinch=True)
        h2 = _typing_hand(0.70, 0.50, is_pinch=True)

        pointers = w._handle_keyboard_mode([h1, h2], settings, now=10.0)
        assert len(pointers) == 2
        assert len(events) == 2
        assert events[0][0] == 0 and events[1][0] == 1
        assert events[0][1] < events[1][1], "Each hand must aim at its own position"

        # Holding the pinch must NOT spam repeated key presses.
        w._handle_keyboard_mode([h1, h2], settings, now=10.2)
        w._handle_keyboard_mode([h1, h2], settings, now=10.5)
        assert len(events) == 2

        # Release Hand 2 only -> Hand 1 stays latched, Hand 2 re-arms and can pinch again.
        h2_open = _typing_hand(0.70, 0.50, is_pinch=False)
        w._handle_keyboard_mode([h1, h2_open], settings, now=10.6)
        h2_pinch_again = _typing_hand(0.72, 0.50, is_pinch=True)
        w._handle_keyboard_mode([h1, h2_pinch_again], settings, now=10.8)
        assert len(events) == 3
        assert events[-1][0] == 1, "Only released Hand 2 should fire on second pinch"
    finally:
        w.tracker.close()


def test_main_window_keyboard_open_pinch_type_and_hide(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr("ui.dashboard.QMessageBox.warning", staticmethod(lambda *a, **k: None))
    cm = ConfigManager(tmp_path / "gestures.json")
    cm.load()
    win = MainWindow(cm)
    typed = []

    class FakeRes:
        ok = True
        performed = True
        message = "typed"

    monkeypatch.setattr(
        win.worker.action_manager,
        "perform",
        lambda action, **kw: (typed.append((action, kw)) or FakeRes()),
    )
    try:
        win.show()
        _pump(120)
        win.show_keyboard_window()
        _pump(100)
        assert win.keyboard_window.isVisible() is True
        assert win.worker.is_keyboard_open() is True

        # Pinch at center of key 'a' -> types 'a'
        nx, ny = win.keyboard_window.button_center_normalized("a")
        win.on_keyboard_pinch(0, nx, ny)
        assert ("type_key", {"key": "a"}) in typed

        # Pinch at HIDE button -> closes keyboard and updates worker flag
        hx, hy = win.keyboard_window.button_center_normalized("HIDE")
        win.on_keyboard_pinch(0, hx, hy)
        _pump(50)
        assert win.keyboard_window.isVisible() is False
        assert win.worker.is_keyboard_open() is False
    finally:
        win.close()
        _pump(100)
