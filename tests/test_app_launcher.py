import sys
from pathlib import Path

import pytest

import core.app_launcher as al
from core.action_manager import ActionManager


def test_resolve_explicit_exe_path(tmp_path: Path):
    exe = tmp_path / "MyCustomApp.exe"
    exe.write_bytes(b"MZ")  # placeholder file; we only test resolution, never run it
    resolved, label = al.resolve_app(str(exe))
    assert resolved == str(exe.resolve())
    assert label == "MyCustomApp"


def test_launch_app_uses_no_shell(monkeypatch):
    calls = []

    if sys.platform.startswith("win"):
        monkeypatch.setattr(al.os, "startfile", lambda p: calls.append(p), raising=False)
    else:
        monkeypatch.setattr(al.subprocess, "Popen", lambda args, **kw: calls.append(args))

    res = al.launch_app("chrome")
    assert res.ok is True
    assert res.performed is True
    assert len(calls) == 1
    launched = calls[0]
    assert isinstance(launched, str), "Should launch a resolved path directly, not a command list with shell args"
    assert "chrome" in launched.lower()


def test_launch_url_opens_browser_only(monkeypatch):
    opened = []
    monkeypatch.setattr(al.webbrowser, "open", lambda url: opened.append(url))
    res = al.launch_app("https://open.spotify.com")
    assert res.ok and res.performed
    assert opened == ["https://open.spotify.com"]


def test_shell_injection_strings_rejected(monkeypatch):
    started = []
    if sys.platform.startswith("win"):
        monkeypatch.setattr(al.os, "startfile", lambda p: started.append(p), raising=False)
    for bad in ["chrome & calc", "spotify | whoami", "notepad; calc", "chrome > out.txt"]:
        res = al.launch_app(bad)
        assert res.performed is False
    assert started == []


def test_unknown_app_gives_helpful_error(monkeypatch):
    started = []
    if sys.platform.startswith("win"):
        monkeypatch.setattr(al.os, "startfile", lambda p: started.append(p), raising=False)
    res = al.launch_app("definitely_not_a_real_app_xyz123")
    assert res.ok is False
    assert res.performed is False
    assert "Browse" in res.message
    assert started == []


def test_resolve_common_presets_on_this_machine():
    # Read-only resolution checks; verifies paths exist if found, never launches them.
    for preset in ("chrome", "spotify", "opencode", "edge", "notepad"):
        resolved, _label = al.resolve_app(preset)
        if resolved:
            assert Path(resolved).exists(), f"{preset} resolved to nonexistent path {resolved}"


def test_opencode_prefers_desktop_gui_not_cli_or_hidden(monkeypatch, tmp_path):
    # Simulate Programs directory containing hidden prestage CLI and real desktop app.
    programs = tmp_path / "Programs"
    hidden = programs / ".@opencode-aidesktop.prestage-123"
    hidden.mkdir(parents=True)
    (hidden / "opencode-cli.exe").write_bytes(b"MZ")

    real = programs / "@opencode-aidesktop"
    real.mkdir(parents=True)
    gui_exe = real / "OpenCode.exe"
    gui_exe.write_bytes(b"MZ")

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(al.shutil, "which", lambda *_a, **_k: None)
    monkeypatch.setattr(al, "_registry_app_path", lambda *_a, **_k: None)

    resolved, label = al.resolve_app("opencode")
    assert resolved == str(gui_exe)
    assert label == "OpenCode"


def test_action_manager_open_app_and_type_key(monkeypatch):
    launched = []
    monkeypatch.setattr(al, "launch_app", lambda app: launched.append(app) or al.ActionResult(True, f"Opened {app}", True))
    am = ActionManager()
    r = am.perform("open_app", app="spotify")
    assert r.performed is True
    assert launched == ["spotify"]

    # type_key goes through pyautogui without shell
    typed = []
    pressed = []

    class FakePG:
        def write(self, s):
            typed.append(s)

        def press(self, k):
            pressed.append(k)

    import core.action_manager as am_mod
    monkeypatch.setattr(am_mod, "pyautogui", FakePG())
    r1 = am.perform("type_key", key="A")
    r2 = am.perform("type_key", key="BACKSPACE")
    assert r1.performed and r2.performed
    assert typed == ["A"]
    assert pressed == ["backspace"]
