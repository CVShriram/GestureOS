"""Microphone finger-snap detector for GestureOS.

Listens to microphone audio and detects three finger snaps within a short
window to activate the camera. Uses simple amplitude/energy spike detection
with a refractory period and a rolling time window.

No audio is recorded or stored.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Callable, Deque, List, Optional

import numpy as np

try:
    import sounddevice as sd
except Exception as exc:  # pragma: no cover - depends on environment
    sd = None
    _SD_IMPORT_ERROR = exc
else:
    _SD_IMPORT_ERROR = None


class SnapDetector:
    def __init__(
        self,
        sample_rate: int = 16000,
        block_size: int = 1024,
        snap_threshold: float = 0.18,
        min_interval: float = 0.15,
        max_interval: float = 0.75,
        target_snaps: int = 3,
        window_seconds: float = 2.0,
        device: Optional[int] = None,
        on_snap: Optional[Callable[[int], None]] = None,
        on_activate: Optional[Callable[[], None]] = None,
        on_status: Optional[Callable[[str], None]] = None,
    ) -> None:
        self.sample_rate = sample_rate
        self.block_size = block_size
        self.snap_threshold = float(snap_threshold)
        self.min_interval = float(min_interval)
        self.max_interval = float(max_interval)
        self.target_snaps = int(target_snaps)
        self.window_seconds = float(window_seconds)
        self.device = device
        self.on_snap = on_snap
        self.on_activate = on_activate
        self.on_status = on_status

        self._stream = None
        self._running = False
        self._lock = threading.Lock()
        self._snap_times: Deque[float] = deque()
        self._last_snap_time = 0.0
        self._last_level = 0.0
        self._noise_floor = 0.01
        self._calibration_samples: List[float] = []
        self._calibrated = False
        self._available_error: Optional[Exception] = _SD_IMPORT_ERROR

    @property
    def available(self) -> bool:
        return sd is not None

    @property
    def import_error(self) -> Optional[Exception]:
        return self._available_error

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def last_level(self) -> float:
        return self._last_level

    def start(self) -> bool:
        if not self.available:
            self._emit_status(f"Microphone unavailable: {self._available_error}")
            return False
        with self._lock:
            if self._running:
                return True
            self._snap_times.clear()
            self._last_snap_time = 0.0
            self._calibration_samples = []
            self._calibrated = False
            self._noise_floor = 0.01
            try:
                self._stream = sd.InputStream(
                    samplerate=self.sample_rate,
                    blocksize=self.block_size,
                    channels=1,
                    dtype="float32",
                    callback=self._callback,
                    device=self.device,
                )
                self._stream.start()
                self._running = True
            except Exception as exc:
                self._stream = None
                self._running = False
                self._emit_status(f"Mic start failed: {exc}")
                return False
        self._emit_status("Listening for 3 finger snaps...")
        return True

    def stop(self) -> None:
        with self._lock:
            self._running = False
            stream = self._stream
            self._stream = None
        if stream is not None:
            try:
                stream.stop()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass
        self._emit_status("Microphone stopped")

    def _callback(self, indata, frames, time_info, status) -> None:  # noqa: ANN001
        if status:
            # Status messages from sounddevice are informational (over/underflow).
            pass
        if not self._running:
            return
        mono = np.asarray(indata).reshape(-1)
        self.process_block(mono)

    def process_block(self, samples: np.ndarray, timestamp: Optional[float] = None) -> bool:
        """Process an audio block and return True if activation was triggered.

        This is separated for unit testing with simulated input.
        """
        ts = float(timestamp if timestamp is not None else time.monotonic())
        if samples is None or len(samples) == 0:
            return False

        # Normalize to [-1, 1] float.
        data = np.asarray(samples, dtype=np.float32).reshape(-1)
        if data.size == 0:
            return False

        # Use peak and RMS; snaps are sharp transients.
        rms = float(np.sqrt(np.mean(data * data)))
        peak = float(np.max(np.abs(data)))
        level = max(rms * 4.0, peak)  # emphasize transient peaks
        self._last_level = level

        # Quick calibration from ambient noise.
        if not self._calibrated:
            self._calibration_samples.append(level)
            if len(self._calibration_samples) >= 10:
                baseline = float(np.median(self._calibration_samples))
                # Noise floor clamps threshold to avoid hypersensitivity.
                self._noise_floor = max(0.005, baseline)
                self._calibrated = True
            return False

        dynamic_threshold = max(self.snap_threshold, self._noise_floor * 4.5)
        # Also require a sharpness condition: peak notably above RMS.
        is_sharp = peak > (rms * 2.2) and peak > 0.03
        if level < dynamic_threshold or not is_sharp:
            return False

        with self._lock:
            if ts - self._last_snap_time < self.min_interval:
                return False
            # If too long since last snap, reset sequence.
            if self._snap_times and (ts - self._snap_times[-1]) > self.max_interval:
                self._snap_times.clear()
            self._snap_times.append(ts)
            self._last_snap_time = ts
            # Keep only recent snaps.
            while self._snap_times and (ts - self._snap_times[0]) > self.window_seconds:
                self._snap_times.popleft()
            count = len(self._snap_times)

        if self.on_snap:
            try:
                self.on_snap(count)
            except Exception:
                pass
        self._emit_status(f"Snap detected ({count}/{self.target_snaps})")

        if count >= self.target_snaps:
            with self._lock:
                self._snap_times.clear()
            if self.on_activate:
                try:
                    self.on_activate()
                except Exception:
                    pass
            return True
        return False

    def _emit_status(self, message: str) -> None:
        if self.on_status:
            try:
                self.on_status(message)
            except Exception:
                pass

    def reset(self) -> None:
        with self._lock:
            self._snap_times.clear()
            self._last_snap_time = 0.0
            self._calibration_samples = []
            self._calibrated = False
