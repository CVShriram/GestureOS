# GestureOS – AI-Powered Touchless Desktop Controller

GestureOS is a local Windows desktop app that lets you control your laptop with hand gestures using your built-in webcam. It uses **MediaPipe** hand landmarks + **OpenCV** for real-time tracking, and a simple snap-based activation flow (with manual/keyboard fallbacks).

> Privacy-first: all processing happens locally. No cloud APIs, no webcam footage recording, no microphone recordings.

## Features

- **Standby mode on startup** (camera off)
- **Triple finger-snap activation** (3 snaps within ~2 seconds) to turn the camera on
- **Manual/keyboard fallbacks** (works even if mic is unavailable)
- **Real-time two-hand tracking** with up to 2 hands (21 landmarks each) + skeleton overlay
- **Strict gesture recognition** (geometric rules that separate thumbs up from closed fist/open palm, stability checks, cooldowns)
- **Customizable app launching per gesture**: open Chrome, OpenCode, Spotify, Edge, Firefox, Safari (on macOS), or **any `.exe` via Browse** — configurable in the dashboard and saved to `config/gestures.json`
- **On-screen touchless QWERTY keyboard** with **two-hand pinch typing** (each hand has its own colored cursor and independent pinch latch; never steals focus from the app you're typing into)
- **Small top-right preview window** showing your camera feed + detected gesture/action in real time
- **Polished PySide6 dashboard** (dark/cyan theme) with live status, FPS, live gesture reference, and activity log
- **Configurable gesture mappings** via `config/gestures.json` (predefined action types only; app targets validated and launched without a shell)
- **Global emergency controls**: pause/resume, emergency stop, and exit shortcuts

## Gesture Mapping (Default)

| Gesture | Default Action | Customizable? |
|---|---|---|
| Thumbs up | Open Chrome (via `open_app` target `chrome`) | Yes — any action or any app |
| Thumbs down | Mute/unmute system audio | Yes — any action or any app |
| Closed fist | Minimize all windows | Yes |
| Open palm | Open/close on-screen keyboard | Yes |
| Peace sign | Open Spotify | Yes — any action or any app |
| Index finger pointing | Move mouse cursor | Yes |
| Thumb and index pinch | **Left mouse click** (when keyboard is closed) / **Type hovered key** (when keyboard is open) | Yes (desktop action) |
| Two-finger movement (index+middle together) | Scroll up/down | Yes |
| Three fingers | Switch applications (Alt+Tab) | Yes |

### How the On-Screen Keyboard Works
1. Show **open palm** (or press `Ctrl+Shift+K` / click **Show Keyboard**) to open the keyboard docked at the bottom of your screen.
2. Once open, **normal gestures pause** and both hands enter **typing mode**:
   - Move your **index fingertip** to aim. **Hand 1** has a **cyan dot** and **Hand 2** has a **pink dot** directly on the on-screen keyboard.
   - **Pinch (touch thumb tip to index tip)** while pointing at a key to press it.
   - **Both hands work simultaneously** and independently — each hand has its own pinch latch (one key press per pinch; release pinch to type the next letter).
   - Types into whichever application is focused (Notepad, Chrome, VS Code, etc.) because the keyboard never steals window focus.
   - `Shift` capitalizes the next letter, `Caps` toggles caps lock, `Backspace` deletes, `Enter` presses Enter, `Clear` clears only the keyboard's preview bar.
3. To close the keyboard: **pinch the `Hide` key**, show **open palm again** (after relaxing your hand), press `Ctrl+Shift+K`, or click the window's close button.
4. When the keyboard is **closed**, **pinch is a normal left mouse click** again.

### Customizing Which App a Gesture Opens
Works on any new laptop after cloning your repo:
1. In the dashboard's **Settings (Gesture Mapping & Apps)** panel, set a gesture (e.g. `Thumbs up`, `Thumbs down`, or `Peace sign`) to **`Open custom app`**.
2. In the box that appears next to it, either:
   - Pick/type a preset name: `chrome`, `opencode`, `spotify`, `edge`, `firefox`, `safari` (macOS), `notepad`, `calculator`, `vscode`, `explorer`, `paint`, `taskmgr` — or type an `https://` URL.
   - Or click **`Browse`** and select any program's `.exe` (or `.lnk` shortcut) file on that laptop.
3. It saves automatically to `config/gestures.json` and applies immediately.
> **Note on macOS/Safari:** GestureOS's hotkeys and audio mute are designed for Windows 10/11. Safari is only available on macOS, not Windows — on Windows choose `chrome`, `edge`, or `firefox` (or browse to any browser's `.exe`).

## Technology Stack

- **Python** (recommended: 3.10 or 3.11 on Windows)
- **OpenCV** (`opencv-contrib-python` 4.10.x) for camera capture/display
- **MediaPipe** for 21-point hand landmark detection
- **NumPy** for audio/geometry math
- **PyAutoGUI** for mouse/keyboard desktop control
- **sounddevice** for microphone input (snap detection)
- **PySide6** for the desktop dashboard UI
- **pycaw/comtypes** (Windows) for reliable system mute toggle

> Compatibility notes:
> - `mediapipe==0.10.21` is pinned because `0.10.14` was not published for Windows on PyPI, and newer MediaPipe releases removed the classic `mp.solutions.hands` API.
> - `opencv-contrib-python` (4.10.x) is used instead of `opencv-python` to avoid two OpenCV packages overwriting `cv2` at the same time.
> - `numpy<2` is pinned for MediaPipe binary compatibility.

## Project Structure

```text
GestureOS/
├── main.py
├── requirements.txt
├── README.md
├── LICENSE
├── .gitignore
├── setup.bat
├── start.bat
├── config/
│   └── gestures.json
├── core/
│   ├── __init__.py
│   ├── action_manager.py
│   ├── app_launcher.py
│   ├── audio_detector.py
│   ├── camera.py
│   ├── config_manager.py
│   ├── gesture_recognizer.py
│   ├── hand_tracker.py
│   └── hotkeys.py
├── ui/
│   ├── __init__.py
│   ├── dashboard.py
│   └── keyboard.py
├── tests/
│   ├── __init__.py
│   ├── test_action_manager.py
│   ├── test_app_launcher.py
│   ├── test_audio.py
│   ├── test_camera.py
│   ├── test_config.py
│   ├── test_cooldowns.py
│   ├── test_gestures.py
│   ├── test_hotkeys.py
│   ├── test_keyboard.py
│   └── test_ui_smoke.py
└── assets/
```

## Setup (Windows 10/11)

### Prerequisites
- Windows 10 or Windows 11
- Python **3.10 or 3.11** installed and on PATH
- A working webcam and microphone (microphone optional if using manual activation)
- Internet connection for the first dependency install

### Install
1. Open the project folder in File Explorer.
2. Double-click `setup.bat`.

What `setup.bat` does:
- Creates `.venv` (virtual environment)
- Upgrades pip
- Installs dependencies from `requirements.txt`
- Shows clear errors if setup fails

> If `mediapipe` fails to install, the most common reason is an unsupported Python version. Use Python 3.10/3.11.

## Run

Double-click `start.bat`.

The app starts in **standby mode**:
- Microphone listening is started automatically (if available)
- Camera remains off until activated

## How to Use

### Activate the camera
- **Primary:** Snap your fingers **3 times within ~2 seconds**
- **Fallback button:** Click **Start Camera**
- **Fallback shortcut:** Press `Ctrl + Shift + E` (toggle camera)

All keyboard shortcuts below are **global on Windows** — they work even when another app (like Chrome or a game) is focused.

When activated, you’ll see:
- A notification in the app status/log
- The main dashboard camera feed
- A **small top-right preview window** showing yourself and the currently detected gesture/action (useful to verify it’s working)

### Deactivate / return to standby
- Click **Stop Camera**, or press `Ctrl + Shift + E` again
- The webcam is released when deactivated

### Pause/resume gesture control
- Click **Pause/Resume Controls**, or
- Press `Ctrl + Shift + P` (immediate pause), or
- Map any gesture to **Pause/resume gesture controls** in Settings.

### Keyboard shortcuts (global on Windows)
- `Ctrl + Shift + E` — Toggle camera
- `Ctrl + Shift + K` — Toggle on-screen keyboard
- `Ctrl + Shift + M` — Toggle microphone listening
- `Ctrl + Shift + P` — Force pause gesture controls
- `Ctrl + Shift + X` — Emergency stop (pauses controls, stops camera and mic)
- `Ctrl + Shift + Q` — Quit app
- PyAutoGUI fail-safe is enabled: moving the mouse to the top-left corner triggers a fail-safe (app pauses controls)

## How to Test Each Gesture (Manual)

For best results: good lighting, keep your hand 0.5–1.5m from the camera, hold each gesture steady for ~0.5 seconds.

1. **Thumbs up** -> Thumb pointing straight up above knuckles, 4 fingers curled -> Opens configured app (default Chrome)
2. **Thumbs down** -> Thumb pointing straight down below knuckles, 4 fingers curled -> Mute/unmute (customizable to open an app too)
3. **Closed fist** -> All 4 fingers curled, thumb tucked/sideways -> Minimize all windows (Win+D)
4. **Open palm** -> All 5 fingers open -> Opens on-screen keyboard
5. **Peace sign** -> Index + middle in V shape -> Opens Spotify (customizable)
6. **Index finger pointing** -> Cursor follows your index fingertip
7. **Thumb + index pinch** (keyboard closed) -> Left mouse click (cooldown + release latch prevents spam)
8. **Two fingers together moving up/down** -> Scroll
9. **Three fingers (index+middle+ring)** -> Switch apps (Alt+Tab)

### Notes on gesture conflict prevention
- **Thumbs up vs fist vs open palm:** Thumbs up requires all 4 main fingers folded *and* the thumb tip clearly above the index knuckle line and pointing vertically. A fist with the thumb wrapped across the fingers stays `fist`, and an open palm stays `open_palm`. The thumb curl check uses rotation-invariant projection onto the wrist-to-knuckle axis.
- Pinch is prioritized over pointing, with hysteresis (`0.34` to engage, `0.45` to release) so holding a pinch never types a letter twice.
- Two-finger scroll requires fingers close together; peace requires a V shape.
- Gestures must remain stable for several frames before triggering.

## Configuration (Safe by Design)

Edit `config/gestures.json` or use the dashboard Settings panel. Example:

```json
{
  "mappings": {
    "thumbs_up": "open_app",
    "thumbs_down": "open_app",
    "peace": "open_app",
    "open_palm": "toggle_keyboard"
  },
  "action_args": {
    "thumbs_up": { "app": "chrome" },
    "thumbs_down": { "app": "opencode" },
    "peace": { "app": "spotify" }
  }
}
```

Only action types in `SUPPORTED_ACTIONS` are allowed. App targets are validated (shell metacharacters like `& | ; < >` are rejected) and launched via `os.startfile` / `subprocess.Popen` with **no shell**. Unknown/invalid actions are reset to safe defaults, and legacy v1 configs migrate automatically on first load.

## Troubleshooting

### Camera does not start
- Close other apps using the webcam (Zoom/Teams/Browser)
- Check Windows camera privacy settings (allow desktop apps)
- Try a different camera index by editing `Camera(index=0)` in code if needed

### MediaPipe install fails
- Use Python 3.10 or 3.11 on Windows
- Re-run `setup.bat` after installing a compatible Python

### Snap activation doesn’t trigger
- Use the **Start Camera** button or `Ctrl+Shift+E`
- Check microphone permissions in Windows
- Reduce background noise; snaps should be sharp and spaced out

### Mouse moves too fast/jittery
- Adjust `cursor_smoothing` in `config/gestures.json` (higher = snappier, lower = smoother)
- Improve lighting and keep hand within frame

### App controls won’t click/move as expected
- Some apps/windows may block simulated input (admin vs non-admin mismatch)
- Run the app as the same privilege level as the target app

## Architecture Overview

- `core/camera.py` – webcam start/stop/read (releases camera on stop)
- `core/hand_tracker.py` – MediaPipe Hands wrapper (up to 2 hands, 21 landmarks each)
- `core/gesture_recognizer.py` – rule-based gesture classifier + confidence (strict thumbs up/down/fist separation)
- `core/action_manager.py` – predefined desktop actions + typing + custom app open dispatch
- `core/app_launcher.py` – safe app resolution (presets, PATH, Windows Registry App Paths, Start Menu `.lnk`, explicit `.exe` paths, http/https URLs) without a shell
- `core/audio_detector.py` – snap detection (3 snaps in a time window) with noise calibration
- `core/config_manager.py` – JSON config loading/validation/migration/mapping & app-target updates
- `core/hotkeys.py` – global Windows hotkeys via Win32 `RegisterHotKey`
- `ui/dashboard.py` – PySide6 GUI, two-hand worker thread, preview window, shortcut & mapping UI, logs
- `ui/keyboard.py` – always-on-top non-activating on-screen keyboard with two-hand cursor dots and hit-testing
- `main.py` – app entry point

## Privacy

- No images, video, or audio are saved to disk
- Camera frames are processed in memory for real-time control only
- Microphone audio is processed in memory for snap detection only
- All processing is local (no network calls required for core functionality)

## Automated Tests

The repo includes tests for:
- Config loading/validation and mapping safety
- Gesture classification (simulated landmarks)
- Snap detection logic (simulated audio)
- Action manager pause/safety behavior

Run (after setup, from project folder):

```bat
.venv\Scripts\python.exe -m pytest -q
```

## Physical Test Checklist (Manual)

These require real hardware and were **not** automatically verified by this coding environment:
- [ ] Webcam activates on triple snap
- [ ] Landmarks track your real hand accurately
- [ ] Cursor movement feels usable
- [ ] Thumbs up opens your chosen app (and is not confused with fist/open palm)
- [ ] Thumbs down and peace open your configured apps
- [ ] Pinch click works without spam when keyboard is closed
- [ ] Open palm opens the on-screen keyboard and **both hands** can pinch different keys at the same time
- [ ] Mute toggle works on your Windows audio device
- [ ] Microphone permissions/snap detection work on your laptop

## License

MIT License (see `LICENSE`).
