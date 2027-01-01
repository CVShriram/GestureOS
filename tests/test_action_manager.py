from core.action_manager import ActionManager, ActionResult


def test_pause_blocks_other_actions(monkeypatch):
    calls = []
    am = ActionManager(logger=lambda m: calls.append(m))

    monkeypatch.setattr(am, "_open_chrome", lambda **kw: ActionResult(True, "opened", True))
    monkeypatch.setattr(am, "_minimize_all", lambda **kw: ActionResult(True, "minimized", True))

    r1 = am.perform("pause_controls")
    assert r1.ok is True
    assert am.controls_paused is True

    r2 = am.perform("open_chrome")
    assert r2.ok is True
    assert r2.performed is False
    assert "paused" in r2.message.lower()

    # Resume via pause_controls is still allowed
    r3 = am.perform("pause_controls")
    assert am.controls_paused is False
    r4 = am.perform("open_chrome")
    assert r4.performed is True


def test_unknown_action_returns_error():
    am = ActionManager()
    r = am.perform("delete_system32")
    assert r.ok is False
    assert r.performed is False


def test_mouse_move_clamps_away_from_failsafe_and_show_desktop_corner(monkeypatch):
    """(0,0) triggers PyAutoGUI fail-safe (pausing controls); bottom-right corner is Show Desktop."""
    import core.action_manager as mod

    moved = []

    class FakePyAutoGUI:
        @staticmethod
        def size():
            return (1920, 1080)

        @staticmethod
        def moveTo(x, y, _pause=False):
            moved.append((x, y))

    monkeypatch.setattr(mod, "pyautogui", FakePyAutoGUI)
    am = ActionManager()

    am._mouse_move(x=0, y=0)
    assert moved[-1] == (4, 4)

    am._mouse_move(x=99999, y=99999)
    x, y = moved[-1]
    assert x <= 1920 - 20 and y <= 1080 - 10
