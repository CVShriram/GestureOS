"""Hand tracking using MediaPipe Hands.

Returns 21 landmarks per detected hand in normalized and pixel coordinates.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple

try:
    import cv2
except Exception:  # pragma: no cover
    cv2 = None

try:
    import numpy as np
except Exception:  # pragma: no cover
    np = None

try:
    import mediapipe as mp
except Exception as exc:  # pragma: no cover - depends on environment
    mp = None
    _MP_IMPORT_ERROR = exc
else:
    _MP_IMPORT_ERROR = None


@dataclass
class HandData:
    label: str  # "Left" or "Right" (from MediaPipe, mirrored view may appear swapped)
    score: float
    landmarks: List[Tuple[float, float, float]]  # normalized (x,y,z)
    pixels: List[Tuple[int, int]]  # pixel (x,y)
    bbox: Tuple[int, int, int, int]  # x1,y1,x2,y2


class HandTracker:
    def __init__(
        self,
        max_num_hands: int = 1,
        detection_confidence: float = 0.7,
        tracking_confidence: float = 0.6,
    ) -> None:
        self.max_num_hands = max_num_hands
        self.detection_confidence = detection_confidence
        self.tracking_confidence = tracking_confidence
        self._mp_hands = None
        self._hands = None
        self._drawer = None
        self._styles = None
        self._available_error: Optional[Exception] = _MP_IMPORT_ERROR

        if mp is not None:
            self._mp_hands = mp.solutions.hands
            self._hands = self._mp_hands.Hands(
                static_image_mode=False,
                max_num_hands=self.max_num_hands,
                model_complexity=1,
                min_detection_confidence=self.detection_confidence,
                min_tracking_confidence=self.tracking_confidence,
            )
            self._drawer = mp.solutions.drawing_utils
            self._styles = mp.solutions.drawing_styles

    @property
    def available(self) -> bool:
        return self._hands is not None

    @property
    def import_error(self) -> Optional[Exception]:
        return self._available_error

    def process(self, frame_bgr: np.ndarray) -> List[HandData]:
        """Process a BGR frame and return detected hands."""
        if not self.available:
            return []

        h, w = frame_bgr.shape[:2]
        frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        frame_rgb.flags.writeable = False
        results = self._hands.process(frame_rgb)
        frame_rgb.flags.writeable = True

        hands: List[HandData] = []
        if not results.multi_hand_landmarks:
            return hands

        multi_handedness = results.multi_handedness or []
        for idx, hand_landmarks in enumerate(results.multi_hand_landmarks):
            label = "Hand"
            score = 0.0
            if idx < len(multi_handedness) and multi_handedness[idx].classification:
                cls = multi_handedness[idx].classification[0]
                label = cls.label or "Hand"
                score = float(cls.score)

            landmarks: List[Tuple[float, float, float]] = []
            pixels: List[Tuple[int, int]] = []
            xs: List[int] = []
            ys: List[int] = []
            for lm in hand_landmarks.landmark:
                x_n, y_n, z_n = float(lm.x), float(lm.y), float(lm.z)
                x_p, y_p = int(x_n * w), int(y_n * h)
                landmarks.append((x_n, y_n, z_n))
                pixels.append((x_p, y_p))
                xs.append(x_p)
                ys.append(y_p)

            if xs and ys:
                x1, x2 = max(min(xs) - 10, 0), min(max(xs) + 10, w - 1)
                y1, y2 = max(min(ys) - 10, 0), min(max(ys) + 10, h - 1)
            else:
                x1 = y1 = 0
                x2, y2 = w - 1, h - 1

            hands.append(
                HandData(
                    label=label,
                    score=score,
                    landmarks=landmarks,
                    pixels=pixels,
                    bbox=(x1, y1, x2, y2),
                )
            )

        return hands

    def draw(self, frame_bgr: np.ndarray, hands: List[HandData]) -> np.ndarray:
        """Draw landmarks and simple labels on the frame."""
        if not self.available or not hands:
            return frame_bgr

        # Recreate MediaPipe landmark proto-like drawing via normalized landmarks.
        # We use drawing_utils directly on a reconstructed object for fidelity.
        # Simpler: draw circles/lines ourselves to avoid reprocessing.
        for hand in hands:
            pts = hand.pixels
            # Connections from MediaPipe HAND_CONNECTIONS
            connections = self._mp_hands.HAND_CONNECTIONS
            for a, b in connections:
                if a < len(pts) and b < len(pts):
                    cv2.line(frame_bgr, pts[a], pts[b], (0, 220, 255), 2)
            for i, (x, y) in enumerate(pts):
                color = (40, 255, 140) if i in (4, 8, 12, 16, 20) else (255, 200, 0)
                cv2.circle(frame_bgr, (x, y), 4, color, -1)
                cv2.circle(frame_bgr, (x, y), 6, (10, 20, 30), 1)

            x1, y1, x2, y2 = hand.bbox
            cv2.rectangle(frame_bgr, (x1, y1), (x2, y2), (0, 180, 255), 1)
            cv2.putText(
                frame_bgr,
                f"{hand.label} {hand.score:.2f}",
                (x1, max(20, y1 - 8)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                (0, 220, 255),
                1,
                cv2.LINE_AA,
            )
        return frame_bgr

    def close(self) -> None:
        if self._hands is not None:
            try:
                self._hands.close()
            except Exception:
                pass
            self._hands = None
