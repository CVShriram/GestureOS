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
        assert len(events) == 0, "First pinch frame only confirms; must not fire yet"
        w._handle_keyboard_mode([h1, h2], settings, now=10.05)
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
        w._handle_keyboard_mode([h1, h2_open], settings, now=10.65)
        h2_pinch_again = _typing_hand(0.72, 0.50, is_pinch=True)
        w._handle_keyboard_mode([h1, h2_pinch_again], settings, now=10.8)
        w._handle_keyboard_mode([h1, h2_pinch_again], settings, now=10.85)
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


# ---- Refinements: transparent overlay on webcam, direct fingertip + accurate pinch ----

import re

import numpy as np
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtWidgets import QLineEdit

from ui.dashboard import CameraPreviewWindow
from tests.test_gestures import make_hand


def _palm_width(lm) -> float:
    return float(np.hypot(lm[5][0] - lm[17][0], lm[5][1] - lm[17][1]))


def _hand_at(nx: float, ny: float, mode: str = "point", curl=(0.0, 0.0)) -> HandData:
    """Synthetic hand with index fingertip (8) positioned at (nx, ny) in normalized frame coords.

    mode:
      - "point": open pointing hand (index out, thumb out, pd ~ 1.2 -> tracks aim)
      - "palm": open palm (pd ~ 1.2)
      - "approach": fingers converging (pd ~ 0.40 -> between PINCH_ENTER and PINCH_AIM_HOLD)
      - "pinch": thumb and index touching (pd ~ 0.03), index tip at (nx+curl_x, ny+curl_y)
    """
    if mode == "palm":
        base = make_hand({"thumb": True, "index": True, "middle": True, "ring": True, "pinky": True})
    else:
        base = make_hand({"thumb": True, "index": True, "middle": False, "ring": False, "pinky": False})
    lm = [tuple(p) for p in base.landmarks]
    # Translate rigid hand so landmark 8 sits exactly at target point.
    tx = nx + (curl[0] if mode in ("approach", "pinch") else 0.0)
    ty = ny + (curl[1] if mode in ("approach", "pinch") else 0.0)
    dx, dy = tx - lm[8][0], ty - lm[8][1]
    lm = [(x + dx, y + dy, z) for (x, y, z) in lm]

    pw = _palm_width(lm)
    if mode == "approach":
        # Thumb tip placed so pd = 0.40 (converging but not yet pinching).
        d = 0.40 * pw
        lm[4] = (tx + d * 0.8, ty + d * 0.6, 0.0)
        lm[3] = ((lm[2][0] + lm[4][0]) / 2, (lm[2][1] + lm[4][1]) / 2, 0.0)
    elif mode == "pinch":
        lm[4] = (tx + 0.004, ty + 0.004, 0.0)
        lm[3] = (tx - 0.012, ty + 0.035, 0.0)
        lm[2] = (tx - 0.035, ty + 0.07, 0.0)
        lm[6] = (tx - 0.02, ty + 0.07, 0.0)
        lm[7] = (tx - 0.01, ty + 0.035, 0.0)

    pixels = [(int(x * 960), int(y * 540)) for (x, y, _) in lm]
    return HandData(label="Right", score=0.99, landmarks=lm, pixels=pixels, bbox=(0, 0, 20, 20))


def _make_win(tmp_path, monkeypatch):
    monkeypatch.setattr("ui.dashboard.QMessageBox.warning", staticmethod(lambda *a, **k: None))
    cm = ConfigManager(tmp_path / "gestures.json")
    cm.load()
    win = MainWindow(cm)
    typed = []

    class FakeRes:
        ok = True
        performed = True
        message = "ok"

    def fake_perform(action, **kw):
        if action == "type_key":
            typed.append(kw.get("key", ""))
        return FakeRes()

    monkeypatch.setattr(win.worker.action_manager, "perform", fake_perform)
    return win, typed


def test_overlay_transparency_flags_and_readable_letters(qapp):
    kb = OnScreenKeyboard()
    assert kb.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert kb.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    flags = kb.windowFlags()
    assert flags & Qt.WindowType.WindowStaysOnTopHint
    assert flags & Qt.WindowType.FramelessWindowHint
    assert flags & Qt.WindowType.WindowDoesNotAcceptFocus
    assert kb.focusPolicy() == Qt.FocusPolicy.NoFocus
    assert all(b.focusPolicy() == Qt.FocusPolicy.NoFocus for b in kb._buttons.values())

    m = re.search(r"QPushButton\s*\{\s*background:\s*rgba\([^,]+,[^,]+,[^,]+,\s*(\d+)\)", kb.styleSheet())
    assert m is not None, "Key background must be an rgba() with low alpha"
    alpha_ratio = int(m.group(1)) / 255.0
    assert 0.12 <= alpha_ratio <= 0.25, f"Expected low (~18%) key opacity so fingers show through, got {alpha_ratio:.2f}"
    assert "color: #ffffff" in kb.styleSheet(), "Letter text itself must stay fully opaque"

    # Hovered keys must also stay see-through so the finger sitting on the key remains visible.
    hm = re.search(r'QPushButton\[vstate="hover1"\]\s*\{[^}]*background:\s*rgba\([^,]+,[^,]+,[^,]+,\s*(\d+)\)', kb.styleSheet())
    assert hm is not None
    assert int(hm.group(1)) / 255.0 <= 0.25, "Hover highlight must not hide the finger underneath"

    # Must be able to size down to smaller webcam rectangles without a hard minimum size.
    kb.resize(340, 210)
    assert kb.width() == 340 and kb.height() == 210


def test_keyboard_window_render_keeps_low_alpha_key_fill_and_opaque_glyph(qapp):
    """Regression test: intermediate container stylesheets can wipe child alpha in Qt backing store.

    Render the actual keyboard window into an image and verify key interiors carry low alpha
    (~18% / ~46 out of 255, and still low when hovered) while letter glyphs stay opaque white.
    """
    from PySide6.QtGui import QImage

    kb = OnScreenKeyboard()
    kb.resize(800, 448)
    kb.show()
    _pump(60)
    try:
        kb.update_pointers([])  # ensure no hover state
        _pump(20)
        pm = kb.grab()
        img = pm.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
        dpr = pm.devicePixelRatio()
        btn = kb._buttons["h"]
        tl = btn.mapTo(kb, QPoint(0, 0))
        # Interior corner away from centered letter glyph
        c_fill = img.pixelColor(int((tl.x() + 7) * dpr), int((tl.y() + btn.height() * 0.3) * dpr))
        assert 35 <= c_fill.alpha() <= 62, (
            f"Key fill alpha must be ~18% (~46/255) so fingers show through, got {c_fill.alpha()} — "
            "check no container stylesheet is wiping child alpha"
        )

        # Hovered key interior must still be see-through (fingers visible on the highlighted key).
        kb.update_pointers([(0, *kb.button_center_normalized("h"), False)])
        _pump(20)
        pm_h = kb.grab()
        img_h = pm_h.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
        c_hov = img_h.pixelColor(int((tl.x() + 7) * dpr), int((tl.y() + btn.height() * 0.3) * dpr))
        assert 25 <= c_hov.alpha() <= 70, f"Hovered key must stay see-through, got alpha {c_hov.alpha()}"
        kb.update_pointers([])
        _pump(20)

        # Glyph center area must contain pure opaque white pixels
        alphas_rgb = []
        for fx in range(30, 71, 5):
            for fy in range(25, 76, 5):
                lx = tl.x() + btn.width() * fx / 100.0
                ly = tl.y() + btn.height() * fy / 100.0
                c = img.pixelColor(int(lx * dpr), int(ly * dpr))
                alphas_rgb.append((c.red(), c.green(), c.blue(), c.alpha()))
        whites = [p for p in alphas_rgb if p[0] > 240 and p[1] > 240 and p[2] > 240 and p[3] >= 250]
        assert whites, f"Expected opaque white letter pixels on 'h', max seen={max(alphas_rgb, key=lambda p: p[3])}"
    finally:
        kb.close()
        kb.deleteLater()
        _pump(20)


def test_video_display_global_rect_matches_qlabel_pixmap(qapp):
    preview = CameraPreviewWindow()
    preview.resize(520, 430)  # non-16:9 -> letterboxed 16:9 frame
    preview.show()
    preview.update_frame(np.zeros((540, 960, 3), dtype=np.uint8))
    _pump(80)
    try:
        rect = preview.video_display_global_rect()
        lbl = preview.video_label
        pm = lbl.pixmap()
        assert abs(rect.width() - pm.width()) <= 2
        assert abs(rect.height() - pm.height()) <= 2
        # A fingertip at normalized (0.25, 0.40) in the frame must map to that exact screen point.
        nx, ny = 0.25, 0.40
        overlay_screen_pt = QPoint(rect.x() + int(nx * rect.width()), rect.y() + int(ny * rect.height()))
        cr = lbl.contentsRect()
        pm_origin = QPoint(cr.x() + (cr.width() - pm.width()) // 2, cr.y() + (cr.height() - pm.height()) // 2)
        label_screen_pt = lbl.mapToGlobal(pm_origin + QPoint(int(nx * pm.width()), int(ny * pm.height())))
        assert abs(overlay_screen_pt.x() - label_screen_pt.x()) <= 3
        assert abs(overlay_screen_pt.y() - label_screen_pt.y()) <= 3
    finally:
        preview.close()


def test_direct_fingertip_position_maps_1to1_no_margin_stretch(qapp, tmp_path):
    cm = ConfigManager(tmp_path / "cfg.json")
    cm.load()
    w = GestureWorker(cm)
    try:
        settings = {"cursor_smoothing": 1.0}
        for (tx, ty) in [(0.20, 0.25), (0.81, 0.66), (0.50, 0.50)]:
            w._kb_xy = {}
            pointers = w._handle_keyboard_mode([_hand_at(tx, ty, "point")], settings, now=1.0)
            assert len(pointers) == 1
            _slot, nx, ny, pinching = pointers[0]
            assert abs(nx - tx) < 1e-6 and abs(ny - ty) < 1e-6, "Must use direct mirrored fingertip coords (identity)"
            assert pinching is False
    finally:
        w.tracker.close()


def test_pinch_types_pre_pinch_hovered_key_despite_index_curl(qapp, tmp_path, monkeypatch):
    win, typed = _make_win(tmp_path, monkeypatch)
    try:
        win.show()
        _pump(60)
        win.show_keyboard_window()
        _pump(120)
        w, kb = win.worker, win.keyboard_window

        yx, yy = kb.button_center_normalized("y")
        # Pick curled fingertip destination clearly on another key (row below).
        gx, gy = kb.button_center_normalized("g")
        curl = ((gx - yx) * 0.85, (gy - yy) * 0.85)
        assert kb.key_at_normalized(yx + curl[0], yy + curl[1]) != "y"

        t = 10.0
        # Hover openly over 'y' -> highlighted before pinching.
        for _ in range(6):
            ptrs = w._handle_keyboard_mode([_hand_at(yx, yy, "point")], {}, t)
            kb.update_pointers(ptrs)
            t += 0.05
        assert kb._hover_keys[0] == "y"

        # Fingers converge (pd ~0.40): index tip already drifts slightly, highlight stays on 'y'.
        for _ in range(2):
            ptrs = w._handle_keyboard_mode([_hand_at(yx, yy, "approach", curl=curl)], {}, t)
            kb.update_pointers(ptrs)
            t += 0.05
        assert kb._hover_keys[0] == "y"

        # Full pinch: index tip curls down toward 'g', yet 'y' is typed and stays highlighted.
        for _ in range(4):
            ptrs = w._handle_keyboard_mode([_hand_at(yx, yy, "pinch", curl=curl)], {}, t)
            kb.update_pointers(ptrs)
            t += 0.05

        assert typed == ["y"], f"Expected only hovered key 'y' typed once, got {typed}"
        assert kb._hover_keys[0] == "y"
    finally:
        win.close()
        _pump(80)


def test_latch_survives_hand_dropout_and_allows_double_letters(qapp, tmp_path, monkeypatch):
    win, typed = _make_win(tmp_path, monkeypatch)
    try:
        win.show()
        win.show_keyboard_window()
        _pump(80)
        w, kb = win.worker, win.keyboard_window
        lx, ly = kb.button_center_normalized("l")

        t = 20.0
        for _ in range(4):
            kb.update_pointers(w._handle_keyboard_mode([_hand_at(lx, ly, "point")], {}, t))
            t += 0.05

        # Long pinch -> one keypress only.
        for _ in range(15):
            kb.update_pointers(w._handle_keyboard_mode([_hand_at(lx, ly, "pinch")], {}, t))
            t += 0.05
        assert typed == ["l"]

        # Tracking dropout mid-pinch must NOT re-arm the latch.
        for _ in range(5):
            kb.update_pointers(w._handle_keyboard_mode([], {}, t))
            t += 0.03
        for _ in range(10):
            kb.update_pointers(w._handle_keyboard_mode([_hand_at(lx, ly, "pinch")], {}, t))
            t += 0.05
        assert typed == ["l"], f"Dropout during held pinch caused repeat press: {typed}"

        # Release + separate second pinch on same key -> 'll'.
        for _ in range(3):
            kb.update_pointers(w._handle_keyboard_mode([_hand_at(lx, ly, "point")], {}, t))
            t += 0.05
        assert typed == ["l"]
        for _ in range(2):
            kb.update_pointers(w._handle_keyboard_mode([_hand_at(lx, ly, "pinch")], {}, t))
            t += 0.05
        assert typed == ["l", "l"]
    finally:
        win.close()
        _pump(80)


def test_single_frame_glitch_and_opening_pinch_prevented(qapp, tmp_path, monkeypatch):
    win, typed = _make_win(tmp_path, monkeypatch)
    try:
        win.show()
        win.show_keyboard_window()  # set_keyboard_open(True) requires an open hand first
        _pump(80)
        w, kb = win.worker, win.keyboard_window
        ax, ay = kb.button_center_normalized("a")

        # Already pinching from clicking Chrome's search bar before keyboard opened -> no stray key.
        for i in range(5):
            kb.update_pointers(w._handle_keyboard_mode([_hand_at(ax, ay, "pinch")], {}, 30.0 + i * 0.05))
        assert typed == []

        # Open fingers -> arms pinch cleanly.
        t = 31.0
        for _ in range(3):
            kb.update_pointers(w._handle_keyboard_mode([_hand_at(ax, ay, "point")], {}, t))
            t += 0.05

        # One-frame pinch glitch -> ignored.
        kb.update_pointers(w._handle_keyboard_mode([_hand_at(ax, ay, "pinch")], {}, t))
        t += 0.05
        kb.update_pointers(w._handle_keyboard_mode([_hand_at(ax, ay, "point")], {}, t))
        t += 0.2
        assert typed == []

        # Real 2-frame pinch -> types 'a' once.
        for _ in range(2):
            kb.update_pointers(w._handle_keyboard_mode([_hand_at(ax, ay, "pinch")], {}, t))
            t += 0.05
        assert typed == ["a"]
    finally:
        win.close()
        _pump(80)


def test_adaptive_smoothing_reduces_rest_jitter_and_follows_motion_fast(qapp, tmp_path):
    cm = ConfigManager(tmp_path / "cfg.json")
    cm.load()
    w = GestureWorker(cm)
    try:
        # Small alternating jitter at rest.
        xs = []
        t = 0.0
        for i in range(20):
            raw_x = 0.5 + (0.003 if i % 2 == 0 else -0.003)
            ptrs = w._handle_keyboard_mode([_hand_at(raw_x, 0.5, "point")], {}, t)
            xs.append(ptrs[0][1])
            t += 0.033
        rest_span = max(xs[-10:]) - min(xs[-10:])
        assert rest_span < 0.003, f"Rest jitter not reduced enough: span={rest_span}"

        # Fast hand jump to a distant key -> must reach target quickly without lag.
        xs = []
        for i in range(4):
            ptrs = w._handle_keyboard_mode([_hand_at(0.80, 0.5, "point")], {}, t)
            xs.append(ptrs[0][1])
            t += 0.033
        assert xs[0] > 0.65, "First motion frame should already move substantially toward target"
        assert abs(xs[-1] - 0.80) < 0.02, f"Should settle near target within 4 frames, got {xs[-1]}"
    finally:
        w.tracker.close()


def test_overlay_sits_over_live_preview_rect_without_stealing_focus(qapp, tmp_path, monkeypatch):
    win, _typed = _make_win(tmp_path, monkeypatch)
    try:
        win.show()
        search_bar = QLineEdit(win)
        search_bar.setGeometry(20, 20, 240, 28)
        search_bar.show()
        search_bar.setFocus()
        _pump(80)
        assert QApplication.focusWidget() is search_bar

        win.preview_window.update_frame(np.zeros((540, 960, 3), dtype=np.uint8))
        orig_geom = QRect(win.preview_window.geometry())

        win.show_keyboard_window()
        _pump(150)  # allow deferred geometry sync timer to run

        assert win.keyboard_window.isVisible() is True
        kw = win.keyboard_window
        assert kw.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        assert kw.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus
        assert kw.focusPolicy() == Qt.FocusPolicy.NoFocus
        # On real Windows (native QPA), non-activation flags keep focus on the external app. Offscreen
        # QPA activates every shown QWidget unconditionally, so verify typing itself never moves focus.
        if qapp.platformName() != "offscreen":
            assert QApplication.focusWidget() is search_bar, "Keyboard must not steal focus from active input"
            assert QApplication.activeWindow() not in (kw, win.preview_window)
        else:
            search_bar.setFocus(Qt.FocusReason.OtherFocusReason)
            _pump(20)

        # Typing via pinch and via on-screen button must not change focus from the search bar.
        ky = kw.button_center_normalized("k")
        win.on_keyboard_pinch(0, ky[0], ky[1])
        kw.press_key("a")
        kw.update_pointers([(0, ky[0], ky[1], False)])
        _pump(30)
        if qapp.platformName() != "offscreen":
            assert QApplication.focusWidget() is search_bar, "Typing a key stole focus from search input"
        else:
            assert win.focusWidget() is search_bar

        rect = win.preview_window.video_display_global_rect()
        kw = win.keyboard_window
        assert abs(kw.x() - rect.x()) <= 2
        assert abs(kw.y() - rect.y()) <= 2
        assert abs(kw.width() - rect.width()) <= 2
        assert abs(kw.height() - rect.height()) <= 2

        # Moving hand over normalized (nx, ny) in mirrored video puts overlay point on that exact screen spot.
        nx, ny = 0.30, 0.40
        kb_pt = kw.mapToGlobal(QPoint(int(nx * kw.width()), int(ny * kw.height())))
        video_pt = QPoint(rect.x() + int(nx * rect.width()), rect.y() + int(ny * rect.height()))
        assert abs(kb_pt.x() - video_pt.x()) <= 3 and abs(kb_pt.y() - video_pt.y()) <= 3

        win.hide_keyboard_window()
        _pump(50)
        assert win.keyboard_window.isVisible() is False
        assert win.worker.is_keyboard_open() is False
        assert abs(win.preview_window.geometry().width() - orig_geom.width()) <= 2
        assert abs(win.preview_window.geometry().height() - orig_geom.height()) <= 2
    finally:
        win.close()
        _pump(80)


def test_two_open_palms_close_keyboard_via_run_loop(qapp, tmp_path, monkeypatch):
    """Two open palms held together should close the keyboard and keep it closed while held."""
    monkeypatch.setattr("ui.dashboard.QMessageBox.warning", staticmethod(lambda *a, **k: None))
    cm = ConfigManager(tmp_path / "gestures.json")
    cm.load()
    cm.config.setdefault("settings", {})["mirror_camera"] = True
    win = MainWindow(cm)
    w = win.worker

    # palm1 opens keyboard, away releases, then two palms close it.
    script = [("palm1", 18), ("away", 10), ("two_palms", 25), ("two_palms_hold", 35), ("away", 12), ("palm1", 20)]
    flat = [m for m, n in script for _ in range(n)]
    state = {"i": 0, "done": False, "saw_open": False, "saw_closed_after_two_palms": False}

    def scripted_process(_frame):
        i = state["i"]
        if i >= len(flat):
            return []
        mode = flat[i]
        state["i"] = i + 1
        if mode == "palm1":
            return [_hand_at(0.5, 0.45, "palm")]
        if mode in ("two_palms", "two_palms_hold"):
            return [_hand_at(0.30, 0.45, "palm"), _hand_at(0.70, 0.45, "palm")]
        if mode == "away":
            return [_hand_at(0.5, 0.06, "point")]
        return []

    fake_cam = type("FakeCam", (), {})()
    fake_cam.start = lambda: True
    fake_cam.stop = lambda: None
    fake_cam.is_running = lambda: True

    def fake_read():
        import time as _t
        _t.sleep(0.03)
        if state["i"] >= len(flat):
            state["done"] = True
        return True, np.zeros((540, 960, 3), dtype=np.uint8)

    fake_cam.read = fake_read
    w.camera = fake_cam
    monkeypatch.setattr(w.tracker, "process", scripted_process)
    monkeypatch.setattr(w.tracker, "draw", lambda frame, hands: frame)

    try:
        win.show()
        _pump(80)
        assert w.activate()[0] is True

        import time as _t
        deadline = _t.time() + 40.0
        saw_open = False
        saw_closed_during_hold = False
        while not state["done"] and _t.time() < deadline:
            QApplication.processEvents()
            _t.sleep(0.01)
            if w.is_keyboard_open():
                saw_open = True
            # after we saw it open, during the two_palms_hold segment it must be closed
            if saw_open and state["i"] > (18 + 10 + 25) and not w.is_keyboard_open():
                saw_closed_during_hold = True
            if saw_open and state["i"] > (18 + 10 + 10) and state["i"] <= (18 + 10 + 25 + 35) and w.is_keyboard_open() and saw_closed_during_hold:
                # reopened while palms still held
                raise AssertionError("Keyboard reopened while both palms were still held up")
        w.deactivate()
        _pump(250)

        assert state["done"]
        assert saw_open, "Keyboard never opened from single palm"
        assert saw_closed_during_hold, "Keyboard did not close while both palms were held up"
        # final palm1 after away should reopen keyboard
        assert w.is_keyboard_open() is True
        assert win.keyboard_window.isVisible() is True
    finally:
        win.close()
        _pump(80)


def test_end_to_end_open_palm_then_type_youtube_via_run_loop(qapp, tmp_path, monkeypatch):
    """Full worker loop: open palm opens keyboard, direct fingertip + pinch types 'youtube'
    into the focused input without closing mid-word or stealing focus."""
    monkeypatch.setattr("ui.dashboard.QMessageBox.warning", staticmethod(lambda *a, **k: None))
    cm = ConfigManager(tmp_path / "gestures.json")
    cm.load()
    cm.config.setdefault("settings", {})["mirror_camera"] = True
    win = MainWindow(cm)
    w = win.worker  # already running run_loop() on win.worker_thread in standby

    typed = []
    other_actions = []

    class FakeRes:
        ok = True
        performed = True
        message = "ok"

    def fake_perform(action, **kw):
        if action == "type_key":
            typed.append(kw.get("key", ""))
        else:
            other_actions.append(action)
        return FakeRes()

    monkeypatch.setattr(w.action_manager, "perform", fake_perform)

    # Script of (letter_or_None, mode, n_frames). Key center is resolved dynamically per frame.
    script = [("__palm__", "palm", 12), ("__away__", "point", 6)]
    for ch in "youtube":
        script.append((ch, "point", 6))
        script.append((ch, "approach", 2))
        script.append((ch, "pinch", 3))
        script.append(("__away__", "point", 4))

    flat_frames = [(letter, mode) for letter, mode, n in script for _ in range(n)]
    state = {"i": 0, "done": False}

    def scripted_process(_frame):
        i = state["i"]
        if i >= len(flat_frames):
            return []
        letter, mode = flat_frames[i]
        state["i"] = i + 1

        if letter == "__palm__":
            hand = _hand_at(0.5, 0.45, "palm")
        elif letter == "__away__":
            hand = _hand_at(0.5, 0.06, "point")
        else:
            kx, ky = win.keyboard_window.button_center_normalized(letter)
            if mode == "pinch":
                # Simulate real index curl shifting tip downward during pinch.
                hand = _hand_at(kx, ky, "pinch", curl=(0.010, 0.060))
            else:
                hand = _hand_at(kx, ky, mode)
        return [hand]

    fake_cam = type("FakeCam", (), {})()
    fake_cam.start = lambda: True
    fake_cam.stop = lambda: None
    fake_cam.is_running = lambda: True

    def fake_read():
        # Pace frames to ~25 FPS in real wall-clock time (camera normally blocks like this).
        import time as _t
        _t.sleep(0.03)
        if state["i"] >= len(flat_frames):
            state["done"] = True
            return True, np.zeros((540, 960, 3), dtype=np.uint8)
        return True, np.zeros((540, 960, 3), dtype=np.uint8)

    fake_cam.read = fake_read
    w.camera = fake_cam
    monkeypatch.setattr(w.tracker, "process", scripted_process)
    monkeypatch.setattr(w.tracker, "draw", lambda frame, hands: frame)

    search_bar = QLineEdit(win)
    search_bar.setGeometry(20, 20, 240, 28)

    try:
        win.show()
        search_bar.show()
        search_bar.setFocus()
        _pump(80)
        assert w.activate()[0] is True

        # Pump main thread event loop while real worker thread runs (true production signal flow).
        import time as _t
        deadline = _t.time() + 40.0
        while not state["done"] and _t.time() < deadline:
            QApplication.processEvents()
            _t.sleep(0.01)
        w.deactivate()
        _pump(250)  # drain any remaining queued key/pointer signals

        assert state["done"], f"Loop did not finish all scripted frames in time (got {state['i']}/{len(flat_frames)})"
        assert other_actions == [], f"Desktop gestures leaked during keyboard typing: {other_actions}"
        assert typed == list("youtube"), f"Expected 'youtube' typed into focused app, got {typed!r}"
        assert "".join(typed) == "youtube"
        assert win.keyboard_window.isVisible() is True, "Keyboard closed mid-word!"
        assert w.is_keyboard_open() is True
        if qapp.platformName() != "offscreen":
            assert QApplication.focusWidget() is search_bar, "Typing stole focus away from active input"
        else:
            assert win.keyboard_window.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        # Webcam feed behind keyboard must be clean (no gesture HUD bars covering key rows).
        assert win.preview_window._last_pixmap is not None
    finally:
        win.close()
        _pump(80)
