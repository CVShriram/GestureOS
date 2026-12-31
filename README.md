# GestureOS – AI-Powered Touchless Desktop Controller

GestureOS is a local Windows desktop app that lets you control your laptop with hand gestures using your built-in webcam. It uses **MediaPipe** hand landmarks + **OpenCV** for real-time tracking, and a simple snap-based activation flow (with manual/keyboard fallbacks).

> Privacy-first: all processing happens locally. No cloud APIs, no webcam footage recording, no microphone recordings.

## Features

- **Standby mode on startup** (camera off)
- **Triple finger-snap activation** (3 snaps within ~2 seconds) to turn the camera on
- **Manual/keyboard fallbacks** (works even if mic is unavailable)
- **Real-time hand tracking** with 21 landmarks + skeleton overlay
- **Gesture recognition** (geometric rules, confidence/stability checks, cooldowns)
- **Gesture-to-action control** for common desktop tasks
- **Small top-right preview window** showing your camera feed + detected gesture/action in real time
- **Polished PySide6 dashboard** (dark/cyan theme) with live status, FPS, and activity log
- **Configurable gesture mappings** via `config/gestures.json` (safe predefined actions only)
- **Emergency controls**: pause/resume, emergency stop, and exit shortcuts

## Gesture Mapping (Default)

| Gesture | Action |
|---|---|
| Thumbs up | Open Google Chrome |
| Thumbs down | Mute/unmute system audio |
| Closed fist | Minimize all windows |
| Open palm | Pause/resume gesture controls |
| Peace sign | Play/pause media |
| Index finger pointing | Move mouse cursor |
| Thumb and index pinch | Left mouse click |
| Two-finger movement (index+middle together) | Scroll |
| Three fingers | Switch applications |

## Technology Stack

- **Python** (recommended: 3.10 or 3.11 on Windows)
- **OpenCV** (`opencv-python`) for camera capture/display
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
│   ├── audio_detector.py
│   ├── camera.py
│   ├── config_manager.py
│   ├── gesture_recognizer.py
│   └── hand_tracker.py
├── ui/
│   ├── __init__.py
│   └── dashboard.py
├── tests/
│   ├── __init__.py
│   ├── test_action_manager.py
│   ├── test_audio.py
│   ├── test_config.py
│   └── test_gestures.py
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
- Show an **open palm** (toggle), or
- Click **Pause/Resume Controls**, or
- Press `Ctrl + Shift + P` (immediate pause)

### Emergency controls
- `Ctrl + Shift + X` = Emergency stop (stops camera + mic and pauses controls)
- `Ctrl + Shift + Q` = Quit app
- PyAutoGUI fail-safe is enabled: moving the mouse to the top-left corner can trigger a fail-safe (app will pause controls)

## How to Test Each Gesture (Manual)

For best results: good lighting, keep your hand 0.5–1.5m from the camera, hold each gesture steady for ~0.5 seconds.

1. **Thumbs up** -> Should open Google Chrome (or default browser if Chrome not found)
2. **Thumbs down** -> Should mute/unmute system audio
3. **Closed fist** -> Should minimize all windows (Win+D)
4. **Open palm** -> Should pause/resume gesture controls
5. **Peace sign** -> Should play/pause media
6. **Index finger pointing** -> Cursor should follow your index fingertip
7. **Thumb + index pinch** -> Should trigger a left click (cooldown prevents spam)
8. **Two fingers together moving up/down** -> Should scroll
9. **Three fingers (index+middle+ring)** -> Should switch apps (Alt+Tab)

### Notes on gesture conflict prevention
- Pinch is prioritized over pointing
- Two-finger scroll requires fingers close together; peace requires a V shape
- Gestures must remain stable for several frames before triggering
- Cooldowns prevent repeated actions (mouse move/scroll are continuous but smoothed)

## Configuration (Safe by Design)

Edit `config/gestures.json` to change mappings. Example:

```json
{
  "mappings": {
    "thumbs_up": "open_chrome",
    "thumbs_down": "toggle_mute"
  }
}
```

Only predefined actions are allowed (no arbitrary shell commands). Unknown/invalid actions are automatically reset to safe defaults.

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
- `core/hand_tracker.py` – MediaPipe Hands wrapper (21 landmarks)
- `core/gesture_recognizer.py` – rule-based gesture classifier + confidence
- `core/action_manager.py` – safe, predefined desktop actions (no shell from config)
- `core/audio_detector.py` – snap detection (3 snaps in a time window) with noise calibration
- `core/config_manager.py` – JSON config loading/validation/mapping updates
- `ui/dashboard.py` – PySide6 GUI, worker thread, preview window, shortcuts, logs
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
- [ ] Pinch click works without spam
- [ ] Mute toggle works on your Windows audio device
- [ ] Microphone permissions/snap detection work on your laptop

## License

MIT License (see `LICENSE`).
