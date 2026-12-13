"""Unit tests for PiHID standalone Bezier + asymmetric-easing cursor glide engine."""
import math
import random
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'firmware'))
import human_move


@pytest.mark.parametrize('dx,dy,ms', [
    (420, -180, 240),
    (-900, 350, 320),
    (25, -15, 90),
    (1, 0, 40),
    (0, -1, 40),
    (4096, -4096, 40),
    (-4096, 4096, 450),
])
def test_generate_steps_preserves_exact_sum_and_packet_bounds(dx, dy, ms):
    steps = human_move.generate_steps(dx, dy, ms, rng=random.Random(42))
    assert steps
    assert sum(sx for sx, _, _ in steps) == dx
    assert sum(sy for _, sy, _ in steps) == dy
    assert all(-127 <= sx <= 127 and -127 <= sy <= 127 for sx, sy, _ in steps)
    assert math.isclose(sum(delay for _, _, delay in steps), ms / 1000.0, rel_tol=1e-6, abs_tol=1e-6)


def test_generate_steps_is_deterministic_with_injected_rng():
    a = human_move.generate_steps(360, 220, 220, rng=random.Random(12345))
    b = human_move.generate_steps(360, 220, 220, rng=random.Random(12345))
    assert a == b


def test_short_distance_is_straightened_without_jitter():
    steps = human_move.generate_steps(30, 0, 100, rng=random.Random(7))
    assert all(sy == 0 for _, sy, _ in steps)
    assert sum(sx for sx, _, _ in steps) == 30


def test_long_distance_has_bounded_curve_and_asymmetric_speed_profile():
    steps = human_move.generate_steps(600, 0, 300, rng=random.Random(99))
    xs, ys = [], []
    cx = cy = 0
    for sx, sy, _ in steps:
        cx += sx
        cy += sy
        xs.append(cx)
        ys.append(cy)
    assert cx == 600 and cy == 0
    max_dev = max(abs(y) for y in ys)
    assert 5 <= max_dev <= 90  # 5~14% bow capped at 80px (+1px jitter margin)
    # First 35% of steps should cover notably more than 35% of distance (fast accel, long decel).
    split_idx = max(1, int(len(xs) * 0.35))
    assert xs[split_idx] / 600.0 > 0.40


@pytest.mark.parametrize('args', [
    (0, 0, 100),
    (4097, 0, 100),
    (0, -4097, 100),
    (100, 0, 39),
    (100, 0, 451),
    (True, 0, 100),
    (100, False, 100),
    (100, 0, True),
    (10.5, 0, 100),
])
def test_generate_steps_rejects_invalid_inputs(args):
    with pytest.raises(ValueError):
        human_move.generate_steps(*args)
