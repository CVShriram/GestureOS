# GestureOS - AI-Powered Touchless Desktop Controller

GestureOS is a local desktop app that lets you control your computer with hand gestures using your webcam. It uses **MediaPipe** hand landmarks + **OpenCV** for real-time tracking, a snap-based activation flow (with manual/keyboard fallbacks), and a local PySide6 dashboard.

> Privacy-first: all processing happens locally. No cloud APIs, no webcam footage recording, no microphone recordings.

## What works now (preserved)

- Standby mode on startup (camera off)
- Triple finger-snap activation (3 snaps within ~2 seconds) to turn camera on
- Manual/keyboard fallbacks (works even if mic is unavailable)
- Real-time hand tracking (up to 2 hands, 21 landmarks each) + skeleton overlay
- Gesture recognition with stability checks / cooldowns (same gesture set)
- Customizable app launching per gesture (presets, `.exe`/`.lnk`/`.app` path, or `http(s)` URL)
- On-screen touchless QWERTY keyboard with two-hand pinch typing (non-focus-stealing)
- Small top-right preview window showing camera + detected gesture/action
- Configurable mappings/settings saved to `config/gestures.json`

## Gesture Mapping (Default)

| Gesture | Default Action | Customizable? |
|---|---|---|
| Thumbs up | Open custom app (default: `chrome`) | Yes |
| Thumbs down | Mute/unmute system audio | Yes |
| Closed fist | Minimize all windows | Yes |
| Open palm | Open on-screen keyboard (hold briefly) | Yes |
| Two open palms (both hands, keyboard open) | Close on-screen keyboard | - |
| Peace sign | Open custom app (default: `spotify`) | Yes |
| Index finger pointing | Move mouse cursor | Yes |
| Thumb and index pinch | Left mouse click (keyboard closed) / type hovered key (keyboard open) | Desktop action |
| Two-finger movement (index+middle together) | Scroll up/down (tilt control) | Yes |
| Three fingers | Switch applications (Alt+Tab / Cmd+Tab) | Yes |

### How the On-Screen Keyboard Works
1. Show **open palm** (or press `Ctrl+Shift+K` / click **Show Keyboard**) to open the keyboard over the live webcam preview.
   - Keys are semi-transparent so you can see your fingers; the hovered key is highlighted.
2. While the keyboard is open, desktop gestures pause and typing mode is active:
   - Aim with your **index fingertip** (1:1 to the keyboard overlay).
   - **Pinch (thumb tip to index tip)** to press the highlighted key.
   - Aim locks during pinch convergence so the key does not drift.
   - One key per pinch (release before the next key). `Shift` applies to next letter.
   - Typing is sent to the currently focused app because the keyboard window does not steal focus.
3. Close the keyboard by:
   - **Raising both open palms together** (brief hold), or
   - Pinch the `Hide` key, or
   - Press `Ctrl+Shift+K`, or
   - Hold one relaxed open palm (~1s) without pinching.
   - While both palms remain raised, the keyboard stays closed until you lower your hands.

### How Desktop Mouse Clicking Works (Keyboard Closed)
- **Aim**: Point with your index finger; cursor follows your fingertip (aim locks as you begin pinching).
- **Click**: Pinch thumb+index to trigger one left click. Release past the release threshold before the next click.
- **Click then type flow**: Pinch a target (e.g. search bar), show open palm briefly to open keyboard, type by pinching keys, then show both palms together to close keyboard.
- **Safety guards**: while pinching / shortly after click, risky actions like minimize/app-switch/scroll are blocked. A deliberate clean fist held briefly can still minimize windows.
- Cursor movement is clamped away from screen corners (prevents PyAutoGUI fail-safe corner and accidental bottom-right "Show desktop" click).

### Scroll (current behavior)
- Make the **two-finger pose** (index + middle up together, ring/pinky down).
- Tilt fingers toward your **left** = scroll down.
- Tilt fingers toward your **right** = scroll up.
- Hold fingers straight up (~vertical) = stop scrolling.
- Scroll speed/deadzone are adjustable in Settings (`Scroll speed`, `Scroll tilt deadzone`).

## System requirements

- **Windows 10/11** (fully supported/tested for hotkeys, mute, app switching/minimize behavior)
- **macOS** (camera/hand tracking/UI can run, but some desktop-control features are OS-specific; see limitations)
- Python **3.10 or 3.11** recommended (matches pinned MediaPipe wheel)
- A working webcam
- Microphone optional (for snap activation; manual activation always available)

## Permissions

### Windows
- **Camera**: Settings > Privacy & security > Camera > allow desktop apps/camera access.
- **Microphone** (optional): Settings > Privacy & security > Microphone > allow desktop apps.
- **Mouse/keyboard control**: PyAutoGUI controls the OS input. If a target app is elevated (Admin), run GestureOS as Admin too.

### macOS
- **Camera**: System Settings > Privacy & Security > Camera > allow Terminal/Python.
- **Microphone** (optional): System Settings > Privacy & Security > Microphone.
- **Accessibility / Input Monitoring** (required for mouse/keyboard control): System Settings > Privacy & Security > Accessibility (and Input Monitoring if prompted) > allow Terminal/Python.
- If macOS blocks control, GestureOS may still show the camera/UI but clicks/typing/scrolling will fail until permissions are granted.

## Setup and run

### Windows (PowerShell)
```powershell
cd path\to\Gesture-OS
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python main.py
```

Alternative (existing scripts): double-click `setup.bat`, then `start.bat`.

### macOS (Terminal)
```bash
cd path/to/Gesture-OS
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python main.py
```

> If `python3.11` is not installed, install Python 3.11 (python.org or Homebrew) and use that interpreter.

## Camera selection

- Default camera index is `0`.
- Change it in the dashboard **Settings**: `Camera index` (saved to `config/gestures.json`).
- Or edit `config/gestures.json` -> `settings.camera_index`.
- Restart camera activation after changing the index.

## Configuration

- `config/gestures.json` stores settings, gesture-to-action mappings, and per-gesture app targets.
- Only supported action types are accepted (invalid values are normalized to safe defaults).
- App targets are validated (shell metacharacters rejected) and launched without a shell.
- `open_app` accepts presets (`chrome`, `edge`, `firefox`, `spotify`, `vscode`, `notepad`, etc.), a local `.exe`/`.lnk`/`.app` path, or an `http(s)` URL.

## Models / assets (no training required)

- No model training is required.
- Hand tracking uses the MediaPipe Hands solution bundled with the `mediapipe` Python package (downloaded via pip). There is no separate model weight file to manually download.
- `assets/` is included for runtime/static assets (currently no required binary asset beyond code + config).

## OS-specific limitations

- **Global hotkeys** (`Ctrl+Shift+...`) are implemented with Windows `RegisterHotKey` and are Windows-only. On macOS, use the dashboard buttons.
- **Mute toggle** uses Windows Core Audio (`pycaw/comtypes`) with a media-key fallback where available.
- **Minimize/Switch** use Windows shortcuts (`Win+D`, `Alt+Tab`) on Windows and macOS shortcuts (`Cmd+M`, `Cmd+Tab`) on macOS where PyAutoGUI supports them.
- **Safari preset** is macOS-only.
- App discovery presets include Windows-specific paths; on macOS prefer a direct `.app` path or URL/preset that resolves on macOS.

## Troubleshooting

### Camera does not start / black preview
- Close other apps using the webcam (Zoom/Teams/Meet/browser).
- Check OS camera permissions.
- Try a different `Camera index` in Settings.
- On Windows, the app tries DirectShow first then falls back automatically.

### `mediapipe` install fails
- Use Python 3.10 or 3.11 (recommended 3.11 on Windows).
- Recreate the virtual environment and reinstall:
  - Windows: delete `.venv`, rerun setup
  - macOS: `rm -rf .venv` then recreate

### Snap activation doesn't trigger
- Use **Start Camera** or the UI button.
- Check microphone permission and input device.
- Reduce background noise; make sharp, spaced snaps.

### Mouse/keyboard control doesn't work
- Windows: don't run target app as Admin unless GestureOS is also Admin.
- macOS: grant Accessibility/Input Monitoring permissions.
- PyAutoGUI fail-safe: moving mouse to a screen corner can trigger fail-safe; GestureOS clamps movement, but avoid forcing the cursor into corners.

### Gestures feel too sensitive / too hard
- Use the dashboard **Settings** panel and save:
  - Pinch: `pinch_enter`, `pinch_release`, `pinch_confirm_frames`
  - Scroll: `scroll_speed`, `scroll_tilt_deadzone`, `scroll_sensitivity`
  - Stability/cooldowns: `gesture_stability_frames`, `click_cooldown_seconds`, etc.

## Tests

Run from the project folder (with venv activated):

```bash
python -m pytest -q
```

Notes:
- UI tests use offscreen Qt where configured (`QT_QPA_PLATFORM=offscreen`).
- This repo includes automated tests for config, gestures, cooldowns/keyboard logic, action manager, and UI smoke.

## Manual hardware checklist (requires your machine)

- [ ] Webcam activates on triple snap
- [ ] Real-hand landmarks track accurately
- [ ] Index-point cursor movement feels usable
- [ ] Pinch click clicks target (no double click / no minimize)
- [ ] Pinch then open palm opens keyboard; typing works in focused app
- [ ] Both palms together close keyboard
- [ ] Two-finger tilt scroll works (left=down, right=up)
- [ ] Mute toggle works on target OS/audio device
- [ ] macOS Accessibility/Camera/Mic permissions verified (if on macOS)

## Privacy

- No images, video, or audio are saved to disk.
- Camera frames and microphone audio are processed in memory only.
- No network calls are required for core functionality.

## License

MIT License (see `LICENSE`).
