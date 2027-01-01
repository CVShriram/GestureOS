"""Camera capture for GestureOS.

Wraps OpenCV VideoCapture with explicit start/stop so the webcam is
released when deactivated (privacy + resource requirement).
"""

from __future__ import annotations

import sys
import threading
import time
from typing import Optional, Tuple

try:
    import cv2
except Exception:  # pragma: no cover
    cv2 = None

try:
    import numpy as np
except Exception:  # pragma: no cover
    np = None


class Camera:
    def __init__(self, index: int = 0, width: int = 960, height: int = 540) -> None:
        self.index = index
        self.width = width
        self.height = height
        self._cap: Optional[cv2.VideoCapture] = None
        self._lock = threading.Lock()
        self._running = False
        self._last_frame: Optional[np.ndarray] = None
        self._last_frame_time = 0.0

    def start(self) -> bool:
        if cv2 is None:
            return False
        with self._lock:
            if self._running and self._cap is not None and self._cap.isOpened():
                return True
            # CAP_DSHOW helps on Windows with startup time / compatibility.
            cap = None
            try:
                if sys.platform.startswith("win"):
                    cap = cv2.VideoCapture(self.index, cv2.CAP_DSHOW)
            except Exception:
                cap = None
            if cap is None or not cap.isOpened():
                if cap is not None:
                    try:
                        cap.release()
                    except Exception:
                        pass
                # Fallback without backend hint (works on Windows/macOS/Linux).
                cap = cv2.VideoCapture(self.index)
            if not cap.isOpened():
                self._cap = None
                self._running = False
                return False
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
            cap.set(cv2.CAP_PROP_FPS, 30)
            self._cap = cap
            self._running = True
            self._last_frame = None
            self._last_frame_time = 0.0
            return True

    def read(self) -> Tuple[bool, Optional[np.ndarray]]:
        with self._lock:
            if not self._running or self._cap is None:
                return False, None
            ok, frame = self._cap.read()
        if not ok or frame is None:
            return False, None
        self._last_frame = frame
        self._last_frame_time = time.time()
        return True, frame

    def stop(self) -> None:
        with self._lock:
            self._running = False
            if self._cap is not None:
                try:
                    self._cap.release()
                except Exception:
                    pass
            self._cap = None
            self._last_frame = None

    def is_running(self) -> bool:
        with self._lock:
            return bool(self._running and self._cap is not None and self._cap.isOpened())

    def get_frame_size(self) -> Tuple[int, int]:
        with self._lock:
            if self._cap is None:
                return self.width, self.height
            w = int(self._cap.get(cv2.CAP_PROP_FRAME_WIDTH) or self.width)
            h = int(self._cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or self.height)
            return w, h
