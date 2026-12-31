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
