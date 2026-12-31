import sys

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from core.hotkeys import GlobalHotkeys


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="Windows-only hotkeys")
def test_global_hotkeys_register_and_stop():
    app = QApplication.instance() or QApplication([])
    hk = GlobalHotkeys()
    states = []
    hk.registered_changed.connect(lambda s: states.append(s))
    hk.start()

    loop = QEventLoop()
    QTimer.singleShot(500, loop.quit)
    loop.exec()

    assert hk.isRunning() is True
    hk.stop()
    assert hk.isRunning() is False
