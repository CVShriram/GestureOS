"""Safe app launcher for customizable gesture actions.

Users can map a gesture to open an app by:
- Preset name / alias: "chrome", "opencode", "spotify", "edge", "firefox",
  "safari", "notepad", "calculator", "vscode", "explorer", "paint", "taskmgr"
- A full path to an .exe or .lnk file (chosen via Browse button)
- An http:// or https:// URL (opened in default browser)

Safety rules:
- Never invokes a shell (`shell=False`, no `cmd /c`, no `os.system`).
- Rejects shell metacharacters so a config string cannot chain commands.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path
from typing import List, Optional, Tuple

try:
    import winreg
except Exception:  # pragma: no cover - non-Windows
    winreg = None

from .action_manager import ActionResult

# Preset key (stored in config) -> display label for UI dropdowns
APP_PRESETS = {
    "chrome": "Google Chrome",
    "opencode": "OpenCode",
    "spotify": "Spotify",
    "edge": "Microsoft Edge",
    "firefox": "Firefox",
    "safari": "Safari (macOS only)",
    "notepad": "Notepad",
    "calculator": "Calculator",
    "vscode": "VS Code",
    "explorer": "File Explorer",
    "paint": "Paint",
    "taskmgr": "Task Manager",
}

# Aliases users might type into the editable app box
_ALIASES = {
    "google chrome": "chrome",
    "chrome.exe": "chrome",
    "open code": "opencode",
    "opencode.exe": "opencode",
    "open-code": "opencode",
    "spotify.exe": "spotify",
    "msedge": "edge",
    "msedge.exe": "edge",
    "microsoft edge": "edge",
    "firefox.exe": "firefox",
    "mozilla firefox": "firefox",
    "safari.exe": "safari",
    "code": "vscode",
    "code.exe": "vscode",
    "visual studio code": "vscode",
    "vs code": "vscode",
    "calc": "calculator",
    "calc.exe": "calculator",
    "notepad.exe": "notepad",
    "mspaint": "paint",
    "mspaint.exe": "paint",
    "task manager": "taskmgr",
    "taskmgr.exe": "taskmgr",
}

_FORBIDDEN_CHARS = set("&|;<>^`\r\n\x00")


def _is_valid_target_string(target: str) -> bool:
    if not target or len(target) > 260:
        return False
    return not any(ch in _FORBIDDEN_CHARS for ch in target)


def _registry_app_path(exe_name: str) -> Optional[str]:
    if winreg is None or not sys.platform.startswith("win"):
        return None
    subkey = rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, subkey) as key:
                val, _ = winreg.QueryValueEx(key, "")
                if val and Path(val).exists():
                    return val
        except Exception:
            continue
    return None


def _first_existing(paths: List[Optional[str]]) -> Optional[str]:
    for p in paths:
        if p and Path(p).exists():
            return str(Path(p))
    return None


def _find_start_menu_shortcut(name: str) -> Optional[str]:
    """Search Start Menu .lnk shortcuts by name (handles installed apps/UWP links)."""
    if not sys.platform.startswith("win"):
        return None
    roots = [
        os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs"),
        os.path.expandvars(r"%ProgramData%\Microsoft\Windows\Start Menu\Programs"),
    ]
    needle = name.lower()
    matches: List[Path] = []
    for root in roots:
        root_path = Path(root)
        if not root_path.exists():
            continue
        try:
            for lnk in root_path.rglob("*.lnk"):
                stem = lnk.stem.lower()
                if "uninstall" in stem:
                    continue
                if needle in stem:
                    matches.append(lnk)
        except Exception:
            continue
    if not matches:
        return None
    # Prefer exact match, then shortest name (most specific app launcher).
    matches.sort(key=lambda p: (p.stem.lower() != needle, len(p.stem)))
    return str(matches[0])


def _candidate_paths(canonical: str) -> List[Optional[str]]:
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    local = os.environ.get("LOCALAPPDATA", "")
    roaming = os.environ.get("APPDATA", "")
    home = str(Path.home())

    if canonical == "chrome":
        return [
            shutil.which("chrome"),
            shutil.which("chrome.exe"),
            _registry_app_path("chrome.exe"),
            rf"{pf}\Google\Chrome\Application\chrome.exe",
            rf"{pf86}\Google\Chrome\Application\chrome.exe",
            str(Path(local) / "Google" / "Chrome" / "Application" / "chrome.exe") if local else None,
        ]
    if canonical == "opencode":
        # Prefer the OpenCode desktop GUI (OpenCode.exe), not hidden updater folders or CLI binaries.
        desktop_gui = []
        opencode_glob = []
        if local:
            programs_dir = Path(local) / "Programs"
            for direct in (
                programs_dir / "@opencode-aidesktop" / "OpenCode.exe",
                programs_dir / "opencode" / "OpenCode.exe",
            ):
                if direct.exists():
                    desktop_gui.append(str(direct))
            try:
                for d in sorted(programs_dir.glob("*opencode*")):
                    name_lower = d.name.lower()
                    if not d.is_dir() or d.name.startswith(".") or ".update" in name_lower or "uninstall" in name_lower:
                        continue
                    for exe in sorted(d.glob("OpenCode.exe")):
                        opencode_glob.append(str(exe))
            except Exception:
                pass
        return [
            *desktop_gui,
            _registry_app_path("OpenCode.exe"),
            *opencode_glob,
            shutil.which("opencode"),
            shutil.which("opencode.exe"),
            _registry_app_path("opencode.exe"),
            str(Path(home) / ".opencode" / "bin" / "opencode.exe"),
        ]
    if canonical == "spotify":
        return [
            shutil.which("spotify"),
            _registry_app_path("Spotify.exe"),
            str(Path(roaming) / "Spotify" / "Spotify.exe") if roaming else None,
            # Microsoft Store Spotify execution alias
            str(Path(local) / "Microsoft" / "WindowsApps" / "Spotify.exe") if local else None,
        ]
    if canonical == "edge":
        return [
            shutil.which("msedge"),
            _registry_app_path("msedge.exe"),
            rf"{pf86}\Microsoft\Edge\Application\msedge.exe",
            rf"{pf}\Microsoft\Edge\Application\msedge.exe",
        ]
    if canonical == "firefox":
        return [
            shutil.which("firefox"),
            _registry_app_path("firefox.exe"),
            rf"{pf}\Mozilla Firefox\firefox.exe",
            rf"{pf86}\Mozilla Firefox\firefox.exe",
        ]
    if canonical == "safari":
        if sys.platform == "darwin":
            return ["/Applications/Safari.app"]
        return [_registry_app_path("Safari.exe"), shutil.which("safari")]
    if canonical == "notepad":
        return [shutil.which("notepad"), r"C:\Windows\System32\notepad.exe"]
    if canonical == "calculator":
        return [shutil.which("calc"), r"C:\Windows\System32\calc.exe"]
    if canonical == "vscode":
        return [
            shutil.which("code"),
            _registry_app_path("Code.exe"),
            str(Path(local) / "Programs" / "Microsoft VS Code" / "Code.exe") if local else None,
            rf"{pf}\Microsoft VS Code\Code.exe",
        ]
    if canonical == "explorer":
        return [r"C:\Windows\explorer.exe", shutil.which("explorer")]
    if canonical == "paint":
        return [r"C:\Windows\System32\mspaint.exe", shutil.which("mspaint")]
    if canonical == "taskmgr":
        return [r"C:\Windows\System32\taskmgr.exe"]
    return []


def resolve_app(target: str) -> Tuple[Optional[str], str]:
    """Resolve a user target to a launchable path/URL.

    Returns (resolved_path_or_url, human_label). resolved is None if not found.
    """
    raw = (target or "").strip()
    if not _is_valid_target_string(raw):
        return None, raw

    # 1. URLs (http/https only)
    lowered = raw.lower()
    if lowered.startswith("http://") or lowered.startswith("https://"):
        return raw, raw

    # 2. Direct file path provided by user (e.g. C:\\Apps\\MyTool.exe or .lnk)
    p = Path(raw).expanduser()
    if (p.suffix.lower() in (".exe", ".lnk", ".app")) and p.exists():
        return str(p.resolve()), p.stem
    if sys.platform == "darwin" and raw.endswith(".app") and p.exists():
        return str(p.resolve()), p.stem

    # 3. Map friendly aliases to canonical preset keys
    key = raw.lower().strip()
    canonical = _ALIASES.get(key, key)

    # Try known preset candidate locations / PATH / registry
    for candidate in _candidate_paths(canonical):
        if not candidate:
            continue
        cp = Path(candidate)
        if cp.exists():
            label = APP_PRESETS.get(canonical, cp.stem)
            return str(cp), label

    # 4. Registry App Paths for "<name>.exe"
    reg = _registry_app_path(canonical if canonical.endswith(".exe") else canonical + ".exe")
    if reg:
        return reg, Path(reg).stem

    # 5. Start Menu shortcut search (Windows)
    lnk = _find_start_menu_shortcut(canonical if canonical != raw.lower() else raw)
    if lnk:
        return lnk, Path(lnk).stem

    # 6. PATH lookup for bare executable name (no spaces / path separators needed)
    if " " not in raw and "/" not in raw and "\\" not in raw:
        which = shutil.which(raw)
        if which and Path(which).exists():
            return which, Path(which).stem

    return None, raw


def launch_app(target: str) -> ActionResult:
    """Launch a resolved app safely without a shell."""
    resolved, label = resolve_app(target)
    if not resolved:
        if (target or "").strip().lower() == "safari" and sys.platform.startswith("win"):
            return ActionResult(
                False,
                "Safari is not installed for Windows. Choose Chrome, Edge, or Browse an .exe in Settings.",
                False,
            )
        return ActionResult(
            False,
            f"Could not find app '{target}'. Open Settings and use Browse... to pick its .exe file.",
            False,
        )

    try:
        if resolved.lower().startswith(("http://", "https://")):
            webbrowser.open(resolved)
            return ActionResult(True, f"Opened {label}", True)

        if sys.platform.startswith("win"):
            # os.startfile uses ShellExecute -> supports .exe, .lnk and Store app aliases.
            os.startfile(resolved)  # type: ignore[attr-defined]  # noqa: S606
            return ActionResult(True, f"Opened {label}", True)

        if sys.platform == "darwin" and resolved.endswith(".app"):
            subprocess.Popen(["open", "-a", resolved], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            subprocess.Popen([resolved], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return ActionResult(True, f"Opened {label}", True)
    except Exception as exc:
        return ActionResult(False, f"Failed to open {label}: {exc}", False)
