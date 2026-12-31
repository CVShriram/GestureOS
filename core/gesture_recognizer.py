"""Gesture recognition from MediaPipe hand landmarks.

Uses geometric rules (finger extension, distances, angles) for stability
and explainability. Designed for demo reliability over ML complexity.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from .hand_tracker import HandData


# Landmark indices (MediaPipe)
WRIST = 0
THUMB_CMC, THUMB_MCP, THUMB_IP, THUMB_TIP = 1, 2, 3, 4
INDEX_MCP, INDEX_PIP, INDEX_DIP, INDEX_TIP = 5, 6, 7, 8
MIDDLE_MCP, MIDDLE_PIP, MIDDLE_DIP, MIDDLE_TIP = 9, 10, 11, 12
RING_MCP, RING_PIP, RING_DIP, RING_TIP = 13, 14, 15, 16
PINKY_MCP, PINKY_PIP, PINKY_DIP, PINKY_TIP = 17, 18, 19, 20


@dataclass
class GestureResult:
    name: str
    confidence: float
    details: Dict[str, float]


def _dist(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _finger_extended(lm: List[Tuple[float, float, float]], tip: int, pip: int, mcp: int) -> bool:
    """A finger is extended if tip is farther from wrist than PIP and the tip is above PIP (lower y)."""
    wrist = lm[WRIST]
    tip_dist = _dist(lm[tip], wrist)
    pip_dist = _dist(lm[pip], wrist)
    mcp_dist = _dist(lm[mcp], wrist)
    # Also check vertical ordering in image coords (y grows downward).
    vertical_ok = lm[tip][1] < lm[pip][1] - 0.01
    return tip_dist > pip_dist * 1.05 and tip_dist > mcp_dist * 1.05 and vertical_ok


def _thumb_extended(lm: List[Tuple[float, float, float]], handedness: str) -> bool:
    """Thumb extension heuristic (tolerant to mirroring/handedness ambiguity)."""
    wrist = lm[WRIST]
    tip = lm[THUMB_TIP]
    ip = lm[THUMB_IP]
    mcp = lm[THUMB_MCP]
    index_mcp = lm[INDEX_MCP]

    spread = _dist(tip, mcp)
    ref = _dist(mcp, wrist) + 1e-6
    away_from_index = _dist(tip, index_mcp)
    palm_ref = _dist(index_mcp, wrist) + 1e-6

    # Directional hint (may be mirrored by camera/MediaPipe labeling).
    dx = tip[0] - ip[0]
    if handedness.lower().startswith("left"):
        directional = dx < -0.015
    else:
        directional = dx > 0.015

    # Fallback: thumb is clearly away from index MCP (open hand / thumbs out).
    open_spread = spread / ref > 0.35 and away_from_index / palm_ref > 0.35
    return (spread / ref > 0.45 and directional) or open_spread


def _thumb_folded(lm: List[Tuple[float, float, float]]) -> bool:
    wrist = lm[WRIST]
    tip = lm[THUMB_TIP]
    index_mcp = lm[INDEX_MCP]
    return _dist(tip, index_mcp) < _dist(index_mcp, wrist) * 0.6


def _finger_states(lm: List[Tuple[float, float, float]], handedness: str) -> Dict[str, bool]:
    return {
        "thumb": _thumb_extended(lm, handedness),
        "index": _finger_extended(lm, INDEX_TIP, INDEX_PIP, INDEX_MCP),
        "middle": _finger_extended(lm, MIDDLE_TIP, MIDDLE_PIP, MIDDLE_MCP),
        "ring": _finger_extended(lm, RING_TIP, RING_PIP, RING_MCP),
        "pinky": _finger_extended(lm, PINKY_TIP, PINKY_PIP, PINKY_MCP),
    }


def _pinch_distance(lm: List[Tuple[float, float, float]]) -> float:
    # Normalized by palm size for camera-distance robustness.
    palm = _dist(lm[INDEX_MCP], lm[PINKY_MCP]) + 1e-6
    return _dist(lm[THUMB_TIP], lm[INDEX_TIP]) / palm


def _is_fist(states: Dict[str, bool], lm: List[Tuple[float, float, float]]) -> bool:
    folded_main = not states["index"] and not states["middle"] and not states["ring"] and not states["pinky"]
    # Thumb may be relaxed; require it not strongly extended upward/outward in a "thumbs up" way.
    thumb_not_up = lm[THUMB_TIP][1] > lm[INDEX_MCP][1] - 0.1
    return folded_main and thumb_not_up


def _is_open_palm(states: Dict[str, bool]) -> bool:
    return all(states.values())


def _is_thumbs_up(states: Dict[str, bool], lm: List[Tuple[float, float, float]]) -> bool:
    if not states["thumb"]:
        return False
    if states["index"] or states["middle"] or states["ring"] or states["pinky"]:
        return False
    # Thumb tip should be clearly above thumb IP and wrist area.
    return lm[THUMB_TIP][1] < lm[THUMB_IP][1] - 0.02 and lm[THUMB_TIP][1] < lm[WRIST][1] - 0.05


def _is_thumbs_down(states: Dict[str, bool], lm: List[Tuple[float, float, float]]) -> bool:
    # Thumb extended but pointing down.
    if states["index"] or states["middle"] or states["ring"] or states["pinky"]:
        return False
    # Use tip below IP and thumb reasonably away from index MCP.
    thumb_away = _dist(lm[THUMB_TIP], lm[INDEX_MCP]) > _dist(lm[INDEX_MCP], lm[WRIST]) * 0.4
    pointing_down = lm[THUMB_TIP][1] > lm[THUMB_IP][1] + 0.02 and lm[THUMB_TIP][1] > lm[WRIST][1]
    return thumb_away and pointing_down


def _is_peace(states: Dict[str, bool], lm: List[Tuple[float, float, float]]) -> bool:
    if not (states["index"] and states["middle"]):
        return False
    if states["ring"] or states["pinky"]:
        return False
    # Fingers should be separated a bit (V shape) to avoid noisy two-finger pose.
    sep = _dist(lm[INDEX_TIP], lm[MIDDLE_TIP])
    palm = _dist(lm[INDEX_MCP], lm[PINKY_MCP]) + 1e-6
    return sep / palm > 0.35


def _is_index_point(states: Dict[str, bool], lm: List[Tuple[float, float, float]]) -> bool:
    if not states["index"]:
        return False
    if states["middle"] or states["ring"] or states["pinky"]:
        return False
    # Thumb can be relaxed either way; but avoid when clearly pinching.
    if _pinch_distance(lm) < 0.35:
        return False
    return True


def _is_three_fingers(states: Dict[str, bool]) -> bool:
    return states["index"] and states["middle"] and states["ring"] and not states["pinky"]


def _is_two_finger_move(states: Dict[str, bool], lm: List[Tuple[float, float, float]]) -> bool:
    # Index + middle extended, others folded. Used for scroll mode.
    if not (states["index"] and states["middle"]):
        return False
    if states["ring"] or states["pinky"]:
        return False
    # Distinguish from peace by requiring fingers closer together (scroll gesture).
    sep = _dist(lm[INDEX_TIP], lm[MIDDLE_TIP])
    palm = _dist(lm[INDEX_MCP], lm[PINKY_MCP]) + 1e-6
    return sep / palm <= 0.45


class GestureRecognizer:
    def __init__(self, pinch_threshold: float = 0.32) -> None:
        self.pinch_threshold = pinch_threshold

    def recognize(self, hand: HandData) -> GestureResult:
        lm = hand.landmarks
        states = _finger_states(lm, hand.label)
        pinch = _pinch_distance(lm)

        details = {
            "pinch": pinch,
            "thumb": 1.0 if states["thumb"] else 0.0,
            "index": 1.0 if states["index"] else 0.0,
            "middle": 1.0 if states["middle"] else 0.0,
            "ring": 1.0 if states["ring"] else 0.0,
            "pinky": 1.0 if states["pinky"] else 0.0,
        }

        # Priority order matters to avoid conflicts.
        # Pinch first (requested), then explicit pose gestures.
        if pinch < self.pinch_threshold and not _is_fist(states, lm):
            # Pinch should override index_point/two-finger when fingers come together.
            conf = max(0.6, min(0.99, 1.0 - (pinch / self.pinch_threshold)))
            return GestureResult("pinch", conf, details)

        if _is_open_palm(states):
            return GestureResult("open_palm", 0.95, details)

        if _is_thumbs_up(states, lm):
            return GestureResult("thumbs_up", 0.93, details)

        if _is_thumbs_down(states, lm):
            return GestureResult("thumbs_down", 0.92, details)

        if _is_fist(states, lm):
            return GestureResult("fist", 0.94, details)

        if _is_three_fingers(states):
            return GestureResult("three_fingers", 0.90, details)

        # Distinguish peace (V) vs two-finger-move (together) before index_point.
        if _is_peace(states, lm):
            return GestureResult("peace", 0.90, details)

        if _is_two_finger_move(states, lm):
            return GestureResult("two_finger_move", 0.86, details)

        if _is_index_point(states, lm):
            return GestureResult("index_point", 0.88, details)

        return GestureResult("none", 0.0, details)
