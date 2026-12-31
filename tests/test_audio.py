import numpy as np

from core.audio_detector import SnapDetector


def test_snap_detector_triggers_on_three_spikes():
    events = {"snaps": [], "activated": 0}
    d = SnapDetector(
        snap_threshold=0.2,
        min_interval=0.1,
        max_interval=0.8,
        target_snaps=3,
        window_seconds=2.0,
        on_snap=lambda c: events["snaps"].append(c),
        on_activate=lambda: events.__setitem__("activated", events["activated"] + 1),
    )

    sr = 16000
    block = 1024

    # Calibration blocks (low noise)
    t = 0.0
    for _ in range(12):
        noise = np.random.default_rng(1).normal(0, 0.005, block).astype(np.float32)
        d.process_block(noise, timestamp=t)
        t += block / sr

    # Helper to make a "snap" (short transient)
    def snap_block():
        rng = np.random.default_rng(7)
        x = rng.normal(0, 0.01, block).astype(np.float32)
        # Sharp transient in the middle
        for i in range(100, 140):
            x[i] += 0.9 * (1.0 - (i - 100) / 40.0)
        return x

    # Three snaps spaced 0.3s apart
    for i in range(3):
        triggered = d.process_block(snap_block(), timestamp=1.0 + i * 0.3)
        # should trigger on the 3rd
        if i < 2:
            assert not triggered
        else:
            assert triggered

    assert events["activated"] == 1
    assert events["snaps"][-1] == 3


def test_snap_detector_ignores_constant_noise():
    d = SnapDetector(snap_threshold=0.2, min_interval=0.1, max_interval=0.8)
    rng = np.random.default_rng(2)
    t = 0.0
    triggered_any = False
    # Calibration + steady noise (no sharp transients)
    for _ in range(40):
        noise = rng.normal(0, 0.03, 1024).astype(np.float32)
        if d.process_block(noise, timestamp=t):
            triggered_any = True
        t += 0.064
    assert triggered_any is False
