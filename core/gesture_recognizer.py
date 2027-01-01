"""Gesture recognition from MediaPipe hand landmarks.

Uses geometric rules (finger curl ratios, thumb direction relative to knuckles,
normalized pinch distance) so gestures work for both left/right hands and at
different angles or distances from the webcam.

Key distinctions handled here:
- Thumbs up vs closed fist: thumb tip must stick clearly ABOVE the knuckle line
  and point upward (not sideways and not tucked across the curled fingers).
- Open palm vs thumbs up: open palm requires the 4 main fingers extended.
- Pinch is prioritized so pinching to click/type never becomes another gesture.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Tuple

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
    details: Dict[str, float] = field(default_factory=dict)


def _dist2d(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> float:
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5


def _projection_ratio(lm: List[Tuple[float, float, float]], tip: int, pip: int, mcp: int) -> float:
    """How far the fingertip reaches along the finger direction relative to PIP.

    Straight finger: ~2.0 - 2.6. Curled finger into palm: < 1.0.
    Rotation-invariant because it projects onto wrist->MCP direction.
    """
    wrist = lm[WRIST]
    vx = lm[mcp][0] - wrist[0]
    vy = lm[mcp][1] - wrist[1]
    norm = (vx * vx + vy * vy) ** 0.5 + 1e-6
    ux, uy = vx / norm, vy / norm

    mcp_pt = lm[mcp]
    pip_proj = (lm[pip][0] - mcp_pt[0]) * ux + (lm[pip][1] - mcp_pt[1]) * uy
    tip_proj = (lm[tip][0] - mcp_pt[0]) * ux + (lm[tip][1] - mcp_pt[1]) * uy
    if pip_proj <= 1e-4:
        return 0.0
    return tip_proj / pip_proj


def _finger_extended(lm: List[Tuple[float, float, float]], tip: int, pip: int, mcp: int) -> bool:
    wrist = lm[WRIST]
    ratio = _projection_ratio(lm, tip, pip, mcp)
    tip_dist = _dist2d(lm[tip], wrist)
    pip_dist = _dist2d(lm[pip], wrist)
    return ratio > 1.35 and tip_dist > pip_dist * 1.03


def _finger_folded(lm: List[Tuple[float, float, float]], tip: int, pip: int, mcp: int) -> bool:
    wrist = lm[WRIST]
    ratio = _projection_ratio(lm, tip, pip, mcp)
    tip_dist = _dist2d(lm[tip], wrist)
    pip_dist = _dist2d(lm[pip], wrist)
    if _finger_extended(lm, tip, pip, mcp):
        return False
    return ratio < 1.15 and tip_dist < pip_dist * 1.10


def _all_four_folded(lm: List[Tuple[float, float, float]]) -> bool:
    return (
        _finger_folded(lm, INDEX_TIP, INDEX_PIP, INDEX_MCP)
        and _finger_folded(lm, MIDDLE_TIP, MIDDLE_PIP, MIDDLE_MCP)
        and _finger_folded(lm, RING_TIP, RING_PIP, RING_MCP)
        and _finger_folded(lm, PINKY_TIP, PINKY_PIP, PINKY_MCP)
    )


def _pinch_outside_palm(lm: List[Tuple[float, float, float]]) -> bool:
    """True when thumb+index tips meet out in front of the palm (a pinch ring), not inside a fist.

    When the thumb wraps sideways across a closed fist, both tips sit back near the knuckle line
    (closer to the wrist than the index knuckle). In a real pinch—even when middle/ring/pinky are
    curled—the touching tips form a contact point clearly in front of the palm.
    """
    wrist = lm[WRIST]
    mx = (lm[THUMB_TIP][0] + lm[INDEX_TIP][0]) * 0.5
    my = (lm[THUMB_TIP][1] + lm[INDEX_TIP][1]) * 0.5
    contact_dist = _dist2d((mx, my, 0.0), wrist)
    knuckle_dist = _dist2d(lm[INDEX_MCP], wrist) + 1e-6
    return contact_dist >= knuckle_dist * 0.95


def _thumb_extended(lm: List[Tuple[float, float, float]], handedness: str) -> bool:
    """Thumb spread outward from palm (informational only; never used alone for thumbs up)."""
    wrist = lm[WRIST]
    tip = lm[THUMB_TIP]
    mcp = lm[THUMB_MCP]
    index_mcp = lm[INDEX_MCP]

    palm_ref = _dist2d(index_mcp, wrist) + 1e-6
    spread = _dist2d(tip, mcp) / palm_ref
    away_from_index = _dist2d(tip, index_mcp) / palm_ref
    return spread > 0.55 and away_from_index > 0.45


def pinch_distance(lm: List[Tuple[float, float, float]]) -> float:
    """Normalized thumb-tip to index-tip distance relative to palm size.

    Uses max(knuckle span, wrist->middle-knuckle length * 0.85) as the scale so turning
    the hand sideways/edge-on to the webcam (where knuckle span foreshortens) does NOT
    inflate pinch distance and block pinches.
    """
    palm_w = _dist2d(lm[INDEX_MCP], lm[PINKY_MCP])
    palm_len = _dist2d(lm[WRIST], lm[MIDDLE_MCP])
    palm = max(palm_w, palm_len * 0.85, 1e-6)
    return _dist2d(lm[THUMB_TIP], lm[INDEX_TIP]) / palm


def is_pinch_contact(lm: List[Tuple[float, float, float]], threshold: float = 0.40) -> bool:
    """True when thumb and index form a pinch at or below `threshold`.

    More forgiving on real pinches (fingertip landmarks touch slightly apart), while
    rejecting thumbs up/down and closed fists whose thumb rests tucked inside the palm.
    """
    if len(lm) < 21:
        return False
    pinch = pinch_distance(lm)
    if pinch > threshold:
        return False
    if _is_thumbs_up(lm) or _is_thumbs_down(lm):
        return False
    if _all_four_folded(lm) and not _pinch_outside_palm(lm) and pinch >= 0.20:
        return False
    return True


def _is_thumbs_up(lm: List[Tuple[float, float, float]]) -> bool:
    """Strict thumbs up: 4 fingers curled, thumb sticking UP above knuckles."""
    if not _all_four_folded(lm):
        return False

    tip = lm[THUMB_TIP]
    ip = lm[THUMB_IP]
    mcp = lm[THUMB_MCP]
    index_mcp = lm[INDEX_MCP]

    # Vertical rise from thumb base to tip (hand-scale independent via palm height)
    palm_h = _dist2d(mcp, lm[WRIST]) + 1e-6
    rise = mcp[1] - tip[1]  # positive when tip is above MCP (image y points down)

    # 1. Thumb points upward: tip above IP and IP above (or near) MCP
    thumb_points_up = tip[1] < ip[1] - 0.015 and rise > 0.35 * palm_h

    # 2. Thumb tip sticks clearly above index knuckle line (separates from closed fist)
    above_knuckles = tip[1] < index_mcp[1] - 0.12 * palm_h

    # 3. Thumb is not folded flat sideways (angle close to vertical)
    dx = abs(tip[0] - mcp[0])
    not_sideways = dx < max(rise * 0.95, 1e-4)

    # 4. Thumb is not pinched to index tip
    not_pinch = _dist2d(tip, lm[INDEX_TIP]) > palm_h * 0.35

    return thumb_points_up and above_knuckles and not_sideways and not_pinch


def _is_thumbs_down(lm: List[Tuple[float, float, float]]) -> bool:
    """Strict thumbs down: 4 fingers curled, thumb pointing DOWN below hand."""
    if not _all_four_folded(lm):
        return False

    tip = lm[THUMB_TIP]
    ip = lm[THUMB_IP]
    mcp = lm[THUMB_MCP]
    index_mcp = lm[INDEX_MCP]

    palm_h = _dist2d(mcp, lm[WRIST]) + 1e-6
    drop = tip[1] - mcp[1]  # positive when tip below MCP

    thumb_points_down = tip[1] > ip[1] + 0.012 and drop > 0.25 * palm_h
    below_knuckles = tip[1] > index_mcp[1] + 0.12 * palm_h
    dx = abs(tip[0] - mcp[0])
    not_sideways = dx < max(drop * 1.1, 1e-4)
    return thumb_points_down and below_knuckles and not_sideways


def _is_open_palm(lm: List[Tuple[float, float, float]]) -> bool:
    return (
        _finger_extended(lm, INDEX_TIP, INDEX_PIP, INDEX_MCP)
        and _finger_extended(lm, MIDDLE_TIP, MIDDLE_PIP, MIDDLE_MCP)
        and _finger_extended(lm, RING_TIP, RING_PIP, RING_MCP)
        and _finger_extended(lm, PINKY_TIP, PINKY_PIP, PINKY_MCP)
    )


def _is_fist(lm: List[Tuple[float, float, float]]) -> bool:
    if not _all_four_folded(lm):
        return False
    return not _is_thumbs_up(lm) and not _is_thumbs_down(lm)


def _is_peace(states: Dict[str, bool], lm: List[Tuple[float, float, float]]) -> bool:
    if not (states["index"] and states["middle"]) or states["ring"] or states["pinky"]:
        return False
    palm = _dist2d(lm[INDEX_MCP], lm[PINKY_MCP]) + 1e-6
    sep = _dist2d(lm[INDEX_TIP], lm[MIDDLE_TIP]) / palm
    return sep > 0.45


def _is_two_finger_move(states: Dict[str, bool], lm: List[Tuple[float, float, float]]) -> bool:
    if not (states["index"] and states["middle"]) or states["ring"] or states["pinky"]:
        return False
    palm = _dist2d(lm[INDEX_MCP], lm[PINKY_MCP]) + 1e-6
    sep = _dist2d(lm[INDEX_TIP], lm[MIDDLE_TIP]) / palm
    # Slightly forgiving separation so "two fingers together" is easier to hold while moving.
    return sep <= 0.55


def _is_index_point(states: Dict[str, bool], lm: List[Tuple[float, float, float]]) -> bool:
    if not states["index"] or states["middle"] or states["ring"] or states["pinky"]:
        return False
    # Keep pointing strict enough that it doesn't fight pinch, but not overly strict.
    return pinch_distance(lm) >= 0.38


def _is_three_fingers(states: Dict[str, bool]) -> bool:
    return states["index"] and states["middle"] and states["ring"] and not states["pinky"]


def _finger_states(lm: List[Tuple[float, float, float]], handedness: str) -> Dict[str, bool]:
    return {
        "thumb": _thumb_extended(lm, handedness),
        "index": _finger_extended(lm, INDEX_TIP, INDEX_PIP, INDEX_MCP),
        "middle": _finger_extended(lm, MIDDLE_TIP, MIDDLE_PIP, MIDDLE_MCP),
        "ring": _finger_extended(lm, RING_TIP, RING_PIP, RING_MCP),
        "pinky": _finger_extended(lm, PINKY_TIP, PINKY_PIP, PINKY_MCP),
    }


class GestureRecognizer:
    def __init__(self, pinch_threshold: float = 0.40) -> None:
        self.pinch_threshold = pinch_threshold

    def recognize(self, hand: HandData) -> GestureResult:
        lm = hand.landmarks
        if len(lm) < 21:
            return GestureResult("none", 0.0, {})

        states = _finger_states(lm, hand.label)
        pinch = pinch_distance(lm)
        thumbs_up = _is_thumbs_up(lm)
        thumbs_down = _is_thumbs_down(lm)
        fist = _is_fist(lm)
        open_palm = _is_open_palm(lm)

        details = {
            "pinch": pinch,
            "thumb": 1.0 if states["thumb"] else 0.0,
            "index": 1.0 if states["index"] else 0.0,
            "middle": 1.0 if states["middle"] else 0.0,
            "ring": 1.0 if states["ring"] else 0.0,
            "pinky": 1.0 if states["pinky"] else 0.0,
        }

        # 1. Pinch first (guarded by is_pinch_contact so closed fist wrap or thumbs up don't click).
        # A pinch with the index finger curled still counts as a pinch as long as the tips meet
        # in front of the palm, preventing pinch attempts from falling through to `fist`.
        # BUT: do not treat as pinch when user is clearly doing a two-finger scroll pose
        # (index+middle extended together, ring/pinky folded) — prevents accidental clicks while scrolling.
        if is_pinch_contact(lm, self.pinch_threshold) and not _is_two_finger_move(states, lm):
            conf = max(0.6, min(0.99, 1.0 - (pinch / max(self.pinch_threshold, 1e-3))))
            return GestureResult("pinch", conf, details)

        # 2. Open palm (all 4 main fingers spread up) -> on-screen keyboard.
        if open_palm:
            return GestureResult("open_palm", 0.95, details)

        # 3. Thumbs up / down (require 4 curled fingers + strict thumb position).
        if thumbs_up:
            return GestureResult("thumbs_up", 0.95, details)
        if thumbs_down:
            return GestureResult("thumbs_down", 0.93, details)

        # 4. Closed fist (curled fingers + thumb NOT up/down).
        if fist:
            return GestureResult("fist", 0.94, details)

        # 5. Multi-finger gestures.
        if _is_three_fingers(states):
            return GestureResult("three_fingers", 0.90, details)
        if _is_peace(states, lm):
            return GestureResult("peace", 0.90, details)
        if _is_two_finger_move(states, lm):
            return GestureResult("two_finger_move", 0.86, details)
        if _is_index_point(states, lm):
            return GestureResult("index_point", 0.88, details)

        return GestureResult("none", 0.0, details)
