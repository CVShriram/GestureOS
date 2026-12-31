import pytest

pytest.importorskip("PySide6")
pytest.importorskip("cv2")

from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from core.config_manager import ConfigManager
from ui.dashboard import MainWindow


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def _pump(ms=200):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def test_ui_startup_and_emergency_stop(qapp, tmp_path, monkeypatch):
    cm = ConfigManager(tmp_path / "gestures.json")
    cm.load()

    # Prevent QMessageBox blocking on headless environments and mic auto-open issues.
    monkeypatch.setattr("ui.dashboard.QMessageBox.warning", staticmethod(lambda *a, **k: None))

    win = MainWindow(cm)
    try:
        win.show()
        _pump(200)

        # Initially standby (camera not active unless snap triggered)
        win.stop_camera()
        _pump(100)
        assert win.worker.is_active() is False

        # Simulate starting and stopping camera using monkeypatched camera to avoid hardware requirement
        monkeypatch.setattr(win.worker.camera, "start", lambda: True)
        monkeypatch.setattr(win.worker.camera, "is_running", lambda: True)
        monkeypatch.setattr(win.worker.camera, "read", lambda: (True, __import__("numpy").zeros((480, 640, 3), dtype="uint8")))

        win.start_camera()
        _pump(300)
        assert win.worker.is_active() is True

        # Emergency stop should pause controls, stop camera & mic
        win.emergency_stop()
        _pump(200)
        assert win.worker.is_active() is False
        assert win.worker.action_manager.controls_paused is True
        assert win.snap_detector.is_running is False
    finally:
        win.close()
        _pump(100)


def test_triple_snap_signal_activates_camera(qapp, tmp_path, monkeypatch):
    cm = ConfigManager(tmp_path / "gestures.json")
    cm.load()
    monkeypatch.setattr("ui.dashboard.QMessageBox.warning", staticmethod(lambda *a, **k: None))

    win = MainWindow(cm)
    calls = []
    try:
        monkeypatch.setattr(win.worker, "is_active", lambda: False)
        monkeypatch.setattr(win, "start_camera", lambda: calls.append("start"))
        # Simulate 2 snaps (no activation yet), then triple-snap activation callback
        win.audio_bridge.snap.emit(1)
        win.audio_bridge.snap.emit(2)
        _pump(50)
        assert calls == []
        win.audio_bridge.activated.emit()
        _pump(50)
        assert calls == ["start"]
    finally:
        win.close()
        _pump(100)
