"""Standalone human-like cursor glide generator (cubic Bezier + asymmetric easing).

Standard-library only so the Pi firmware stays self-contained and testable.
"""
import math
import random

MAX_GLIDE_DELTA = 4096
MIN_DURATION_MS = 40
MAX_DURATION_MS = 450
MAX_PACKET_STEP = 127
STRAIGHT_DISTANCE = 40.0
MAX_BOW_PX = 80.0
ACCEL_SPLIT = 0.35


def _asymmetric_ease(u: float, split: float = ACCEL_SPLIT) -> float:
    """Smooth speed curve: quick acceleration (first 35%), gentle deceleration (last 65%).

    Continuous in position and velocity; starts and ends at zero velocity.
    """
    if u <= 0.0:
        return 0.0
    if u >= 1.0:
        return 1.0
    norm = 1.0 / (split / 2.0 + (1.0 - split) / 3.0)
    if u <= split:
        return norm * (u * u) / (2.0 * split)
    rem = (1.0 - u) / (1.0 - split)
    return norm * (split / 2.0 + ((1.0 - split) / 3.0) * (1.0 - rem * rem * rem))


def _cubic_bezier(t: float, p1: float, p2: float, p3: float) -> float:
    mt = 1.0 - t
    return 3.0 * mt * mt * t * p1 + 3.0 * mt * t * t * p2 + t * t * t * p3


def _split_packet(dx: int, dy: int, delay: float):
    """Split a delta into bounded [-127, 127] USB HID mouse report chunks."""
    chunks = max(
        1,
        (abs(dx) + MAX_PACKET_STEP - 1) // MAX_PACKET_STEP,
        (abs(dy) + MAX_PACKET_STEP - 1) // MAX_PACKET_STEP,
    )
    if chunks == 1:
        return [(dx, dy, delay)]
    result = []
    sent_x = 0
    sent_y = 0
    sub_delay = delay / chunks
    for idx in range(1, chunks + 1):
        target_x = round(dx * idx / chunks) if idx < chunks else dx
        target_y = round(dy * idx / chunks) if idx < chunks else dy
        sx = max(-MAX_PACKET_STEP, min(MAX_PACKET_STEP, target_x - sent_x))
        sy = max(-MAX_PACKET_STEP, min(MAX_PACKET_STEP, target_y - sent_y))
        sent_x += sx
        sent_y += sy
        result.append((sx, sy, sub_delay))
    # Guarantee exact sum even on rounding edge cases.
    rem_x = dx - sent_x
    rem_y = dy - sent_y
    while rem_x or rem_y:
        sx = max(-MAX_PACKET_STEP, min(MAX_PACKET_STEP, rem_x))
        sy = max(-MAX_PACKET_STEP, min(MAX_PACKET_STEP, rem_y))
        rem_x -= sx
        rem_y -= sy
        result.append((sx, sy, 0.0))
    return result


def generate_steps(dx: int, dy: int, duration_ms: int, rng=None):
    """Return [(step_dx, step_dy, delay_s), ...] summing exactly to (dx, dy)."""
    if type(dx) is not int or type(dy) is not int or type(duration_ms) is not int:
        raise ValueError('Glide arguments must be exact integers')
    if not -MAX_GLIDE_DELTA <= dx <= MAX_GLIDE_DELTA or not -MAX_GLIDE_DELTA <= dy <= MAX_GLIDE_DELTA:
        raise ValueError('Glide delta is outside bounded limits')
    if dx == 0 and dy == 0:
        raise ValueError('Glide delta cannot be zero')
    if not MIN_DURATION_MS <= duration_ms <= MAX_DURATION_MS:
        raise ValueError('Glide duration is outside bounded limits')

    r = rng if rng is not None else random.Random()
    dist = math.hypot(dx, dy)
    step_ms = r.uniform(6.0, 8.0)  # 125~166Hz USB report cadence
    n_steps = max(5, int(round(duration_ms / step_ms)))

    if dist <= STRAIGHT_DISTANCE:
        p1x, p1y = dx * 0.30, dy * 0.30
        p2x, p2y = dx * 0.70, dy * 0.70
    else:
        nx, ny = -dy / dist, dx / dist
        sign = -1.0 if r.random() < 0.5 else 1.0
        bow = min(MAX_BOW_PX, dist * r.uniform(0.05, 0.14)) * sign
        t1 = r.uniform(0.22, 0.36)
        t2 = r.uniform(0.64, 0.78)
        w1 = r.uniform(0.75, 1.15)
        w2 = r.uniform(0.55, 0.95)
        p1x = dx * t1 + nx * bow * w1
        p1y = dy * t1 + ny * bow * w1
        p2x = dx * t2 + nx * bow * w2
        p2y = dy * t2 + ny * bow * w2

    total_s = duration_ms / 1000.0
    step_delay = total_s / n_steps
    cur_x = 0
    cur_y = 0
    steps = []
    use_jitter = dist > STRAIGHT_DISTANCE

    for i in range(1, n_steps + 1):
        if i == n_steps:
            tx, ty = dx, dy
        else:
            u = i / n_steps
            s = _asymmetric_ease(u)
            bx = _cubic_bezier(s, p1x, p2x, float(dx))
            by = _cubic_bezier(s, p1y, p2y, float(dy))
            if use_jitter:
                bx += r.choice((-1, 0, 0, 0, 1))
                by += r.choice((-1, 0, 0, 0, 1))
            tx = int(round(bx))
            ty = int(round(by))
        sx = tx - cur_x
        sy = ty - cur_y
        cur_x = tx
        cur_y = ty
        steps.extend(_split_packet(sx, sy, step_delay))

    return steps
