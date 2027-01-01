from core.gesture_recognizer import GestureRecognizer
from core.hand_tracker import HandData


def make_hand(states, pinch=False, label="Right"):
    """Build a synthetic 21-landmark hand.

    states: dict with keys thumb/index/middle/ring/pinky as bool (extended)
    Coordinates are normalized [0,1] with y increasing downward.
    """
    # Base palm layout (roughly upright hand)
    lm = [(0.0, 0.0, 0.0)] * 21
    # Wrist and MCPs
    lm[0] = (0.5, 0.8, 0.0)   # wrist
    lm[1] = (0.42, 0.75, 0.0)  # thumb cmc
    lm[2] = (0.36, 0.66, 0.0)  # thumb mcp
    lm[3] = (0.32, 0.58, 0.0)  # thumb ip
    lm[4] = (0.30, 0.52, 0.0)  # thumb tip (default tucked-ish)

    lm[5] = (0.42, 0.60, 0.0)  # index mcp
    lm[6] = (0.42, 0.50, 0.0)
    lm[7] = (0.42, 0.42, 0.0)
    lm[8] = (0.42, 0.36, 0.0)  # index tip

    lm[9] = (0.50, 0.58, 0.0)   # middle mcp
    lm[10] = (0.50, 0.48, 0.0)
    lm[11] = (0.50, 0.40, 0.0)
    lm[12] = (0.50, 0.34, 0.0)

    lm[13] = (0.58, 0.60, 0.0)  # ring mcp
    lm[14] = (0.58, 0.50, 0.0)
    lm[15] = (0.58, 0.42, 0.0)
    lm[16] = (0.58, 0.36, 0.0)

    lm[17] = (0.64, 0.64, 0.0)  # pinky mcp
    lm[18] = (0.64, 0.56, 0.0)
    lm[19] = (0.64, 0.50, 0.0)
    lm[20] = (0.64, 0.44, 0.0)

    # Helper to set a finger extended/folded
    def set_finger(mcp, pip, dip, tip, extended, x=None):
        if x is not None:
            lm[mcp] = (x, lm[mcp][1], 0.0)
            lm[pip] = (x, lm[pip][1], 0.0)
            lm[dip] = (x, lm[dip][1], 0.0)
            lm[tip] = (x, lm[tip][1], 0.0)
        if extended:
            lm[pip] = (lm[pip][0], lm[mcp][1] - 0.10, 0.0)
            lm[dip] = (lm[dip][0], lm[mcp][1] - 0.18, 0.0)
            lm[tip] = (lm[tip][0], lm[mcp][1] - 0.26, 0.0)
        else:
            # Folded: tip curls back down near palm
            lm[pip] = (lm[pip][0], lm[mcp][1] - 0.06, 0.0)
            lm[dip] = (lm[dip][0], lm[mcp][1] - 0.02, 0.0)
            lm[tip] = (lm[tip][0], lm[mcp][1] + 0.02, 0.0)

    set_finger(5, 6, 7, 8, states.get("index", False), x=0.42)
    set_finger(9, 10, 11, 12, states.get("middle", False), x=0.50)
    set_finger(13, 14, 15, 16, states.get("ring", False), x=0.58)
    set_finger(17, 18, 19, 20, states.get("pinky", False), x=0.64)

    # Thumb: extended means tip far to the side/up depending on pose
    if states.get("thumb", False):
        lm[2] = (0.36, 0.66, 0.0)
        lm[3] = (0.30, 0.60, 0.0)
        lm[4] = (0.24, 0.54, 0.0)  # out to left (extended for right hand mirrored logic)
    else:
        lm[2] = (0.40, 0.68, 0.0)
        lm[3] = (0.44, 0.64, 0.0)
        lm[4] = (0.46, 0.62, 0.0)  # tucked near index

    if pinch:
        # Bring thumb tip and index tip together
        lm[8] = (0.40, 0.45, 0.0)
        lm[4] = (0.41, 0.46, 0.0)
        # keep index somewhat extended upward but close to thumb
        lm[6] = (0.42, 0.52, 0.0)
        lm[7] = (0.41, 0.48, 0.0)

    pixels = [(int(x * 640), int(y * 480)) for (x, y, _) in lm]
    return HandData(label=label, score=0.99, landmarks=lm, pixels=pixels, bbox=(100, 100, 300, 400))


def test_open_palm():
    r = GestureRecognizer()
    hand = make_hand({"thumb": True, "index": True, "middle": True, "ring": True, "pinky": True})
    res = r.recognize(hand)
    assert res.name == "open_palm"


def test_fist():
    r = GestureRecognizer()
    hand = make_hand({"thumb": False, "index": False, "middle": False, "ring": False, "pinky": False})
    # Make sure thumb is not pointing up
    hand.landmarks[4] = (0.46, 0.70, 0.0)
    hand.landmarks[3] = (0.44, 0.66, 0.0)
    res = r.recognize(hand)
    assert res.name == "fist"


def test_thumbs_up():
    r = GestureRecognizer()
    hand = make_hand({"thumb": True, "index": False, "middle": False, "ring": False, "pinky": False})
    # Thumb pointing up clearly
    hand.landmarks[2] = (0.42, 0.62, 0.0)
    hand.landmarks[3] = (0.42, 0.50, 0.0)
    hand.landmarks[4] = (0.42, 0.38, 0.0)  # tip above IP and wrist
    res = r.recognize(hand)
    assert res.name == "thumbs_up"


def test_thumbs_down():
    r = GestureRecognizer()
    hand = make_hand({"thumb": False, "index": False, "middle": False, "ring": False, "pinky": False})
    # Thumb pointing down
    hand.landmarks[2] = (0.42, 0.62, 0.0)
    hand.landmarks[3] = (0.42, 0.72, 0.0)
    hand.landmarks[4] = (0.42, 0.84, 0.0)  # below IP and wrist
    res = r.recognize(hand)
    assert res.name == "thumbs_down"


def test_peace():
    r = GestureRecognizer()
    hand = make_hand({"thumb": False, "index": True, "middle": True, "ring": False, "pinky": False})
    # Separate index and middle tips to form V
    hand.landmarks[8] = (0.40, 0.24, 0.0)
    hand.landmarks[12] = (0.58, 0.24, 0.0)
    res = r.recognize(hand)
    assert res.name == "peace"


def test_index_point():
    r = GestureRecognizer()
    hand = make_hand({"thumb": False, "index": True, "middle": False, "ring": False, "pinky": False})
    res = r.recognize(hand)
    assert res.name == "index_point"


def test_two_finger_move():
    r = GestureRecognizer()
    hand = make_hand({"thumb": False, "index": True, "middle": True, "ring": False, "pinky": False})
    # Keep tips close together (not a V)
    hand.landmarks[8] = (0.47, 0.24, 0.0)
    hand.landmarks[12] = (0.53, 0.24, 0.0)
    res = r.recognize(hand)
    assert res.name == "two_finger_move"


def test_three_fingers():
    r = GestureRecognizer()
    hand = make_hand({"thumb": False, "index": True, "middle": True, "ring": True, "pinky": False})
    res = r.recognize(hand)
    assert res.name == "three_fingers"


def test_pinch_priority_over_index_point():
    r = GestureRecognizer()
    hand = make_hand({"thumb": False, "index": True, "middle": False, "ring": False, "pinky": False}, pinch=True)
    res = r.recognize(hand)
    assert res.name == "pinch"


def test_thumbs_up_not_confused_with_fist_thumb_across_fingers():
    """Real closed fist: thumb rests horizontally across curled index/middle."""
    import math

    r = GestureRecognizer()
    hand = make_hand({"thumb": False, "index": False, "middle": False, "ring": False, "pinky": False})
    # Thumb wrapped sideways over curled fingers, tip BELOW index knuckle (y=0.60)
    hand.landmarks[2] = (0.37, 0.67, 0.0)
    hand.landmarks[3] = (0.41, 0.65, 0.0)
    hand.landmarks[4] = (0.47, 0.635, 0.0)
    res = r.recognize(hand)
    assert res.name == "fist", f"Expected fist, got {res.name}"


def test_thumb_sideways_or_half_up_is_fist_not_thumbs_up():
    r = GestureRecognizer()
    hand = make_hand({"thumb": True, "index": False, "middle": False, "ring": False, "pinky": False})
    # Thumb sticking out to the side at knuckle level (L-shape sideways thumb, not thumbs up)
    hand.landmarks[2] = (0.36, 0.64, 0.0)
    hand.landmarks[3] = (0.31, 0.62, 0.0)
    hand.landmarks[4] = (0.26, 0.60, 0.0)
    res = r.recognize(hand)
    assert res.name == "fist"


def test_curled_index_pinch_in_front_of_palm_is_pinch_not_fist():
    """Pinching with a curled index finger (other fingers folded) must be a pinch, never a fist.

    Previously this fell through to `fist`, which fired `minimize_all` (Win+D) on desktop.
    """
    r = GestureRecognizer(pinch_threshold=0.32)
    hand = make_hand({"thumb": False, "index": False, "middle": False, "ring": False, "pinky": False})
    hand.landmarks[6] = (0.42, 0.53, 0.0)
    hand.landmarks[7] = (0.43, 0.54, 0.0)
    hand.landmarks[8] = (0.45, 0.60, 0.0)   # curled index tip out in front of knuckles
    hand.landmarks[3] = (0.40, 0.62, 0.0)
    hand.landmarks[4] = (0.395, 0.60, 0.0)  # thumb tip meets index tip (pd ~ 0.246)
    res = r.recognize(hand)
    assert res.name == "pinch", f"Expected pinch, got {res.name}"


def test_open_palm_never_classified_as_thumbs_up():
    r = GestureRecognizer()
    # Open palm with thumb stretched high/outward: all 4 fingers extended.
    hand = make_hand({"thumb": True, "index": True, "middle": True, "ring": True, "pinky": True})
    hand.landmarks[4] = (0.22, 0.42, 0.0)
    hand.landmarks[3] = (0.29, 0.50, 0.0)
    res = r.recognize(hand)
    assert res.name == "open_palm"


def test_thumbs_up_rotated_hand_still_detected():
    import math

    r = GestureRecognizer()
    hand = make_hand({"thumb": False, "index": False, "middle": False, "ring": False, "pinky": False})
    hand.landmarks[2] = (0.43, 0.64, 0.0)
    hand.landmarks[3] = (0.43, 0.53, 0.0)
    hand.landmarks[4] = (0.43, 0.41, 0.0)

    # Rotate all landmarks by 22 degrees around the wrist.
    angle = math.radians(22)
    wx, wy = hand.landmarks[0][:2]
    rotated = []
    for x, y, z in hand.landmarks:
        dx, dy = x - wx, y - wy
        rx = wx + dx * math.cos(angle) - dy * math.sin(angle)
        ry = wy + dx * math.sin(angle) + dy * math.cos(angle)
        rotated.append((rx, ry, z))
    hand.landmarks = rotated
    hand.pixels = [(int(x * 640), int(y * 480)) for (x, y, _) in rotated]
    res = r.recognize(hand)
    assert res.name == "thumbs_up", f"Expected thumbs_up after rotation, got {res.name}"
