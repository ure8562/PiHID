"""Bounded HID-only SSH session; shared mouse lock is held by ssh_bridge."""
import json
import os
import select
import sys
import time

import mouse
import wa_keyboard
import human_move
from hid_protocol import BUTTONS, keyboard_packet, validate, validate_state


def release(mouse_fd, keyboard_fd):
    errors = []
    for fd, send, packet in ((mouse_fd, mouse.send, bytes(4)), (keyboard_fd, wa_keyboard.send, bytes(8))):
        if fd is not None:
            try:
                send(fd, packet)
            except Exception as exc:
                errors.append(exc)
    if errors:
        raise RuntimeError('USB release could not be confirmed') from errors[0]


def _wait_interruptible(seconds):
    """Sleep up to `seconds`, waking immediately if stdin closes or receives data."""
    if seconds <= 0:
        return
    try:
        sys.stdin.fileno()
    except (AttributeError, OSError, ValueError):
        time.sleep(seconds)
        return
    if select.select([sys.stdin], [], [], seconds)[0]:
        raise RuntimeError('USB glide interrupted')


def perform(action, mfd, kfd, deadline=None):
    action = validate(action)  # Validate all fields before writing any report.
    op = action['op']
    if op == 'move':
        mouse.send(mfd, mouse.packet(dx=action['dx'], dy=action['dy']))
    elif op == 'wheel':
        mouse.send(mfd, mouse.packet(wheel=action['steps']))
    elif op == 'glide':
        duration_ms = action['duration_ms']
        if deadline is not None and deadline - time.monotonic() < duration_ms / 1000.0 + 0.1:
            raise TimeoutError('USB session lease expired')
        steps = human_move.generate_steps(action['dx'], action['dy'], duration_ms)
        started = time.monotonic()
        elapsed_target = 0.0
        try:
            for sx, sy, delay in steps:
                if sx or sy:
                    mouse.send(mfd, mouse.packet(buttons=0, dx=sx, dy=sy))
                elapsed_target += delay
                wait = started + elapsed_target - time.monotonic()
                if wait > 0:
                    _wait_interruptible(wait)
        finally:
            release(mfd, kfd)
    else:
        try:
            if op == 'key':
                wa_keyboard.send(kfd, keyboard_packet(action['keys']))
            else:
                mouse.send(mfd, mouse.packet(buttons=BUTTONS[action['button']]))
                if op == 'drag':
                    dx, dy = action['dx'], action['dy']
                    while dx or dy:
                        x, y = max(-127, min(127, dx)), max(-127, min(127, dy))
                        mouse.send(mfd, mouse.packet(buttons=BUTTONS[action['button']], dx=x, dy=y))
                        dx, dy = dx - x, dy - y
                        time.sleep(.005)
            time.sleep(action['hold_ms'] / 1000)
        finally:
            release(mfd, kfd)


def run(version=2):
    deadline = time.monotonic() + 8
    operations = 0
    mfd = kfd = None
    ended = False
    try:
        while operations < 128:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([sys.stdin], [], [], min(1, remaining))[0]:
                raise TimeoutError('USB session lease expired')
            line = sys.stdin.readline(1025)
            if not line or len(line) > 1024:
                raise RuntimeError('USB session disconnected or message too large')
            if line.strip() == 'CANCEL' and mfd is None:
                return
            action = json.loads(line)
            operations += 1
            if action == {'op': 'end'}:
                ended = True
                break
            if version in (4,5) and action == {'op': 'cycle'}:
                # Release both devices before accepting a new bounded input
                # cycle, without terminating the authenticated SSH stream.
                release(mfd, kfd)
                deadline = time.monotonic() + 8
                operations = 0
                print(f'OK cycle-v{version}', flush=True)
                continue
            if version>=3 and not (version==5 and isinstance(action,dict) and action.get('op')!='state'):
                validate_state(action)
            else:
                validate(action)
            if mfd is None:
                mfd = os.open('/dev/hidg0', os.O_WRONLY | os.O_NONBLOCK)
                kfd = os.open(str(wa_keyboard.NODE), os.O_WRONLY | os.O_NONBLOCK)
            if version>=3 and action['op']=='state':
                # Full desired state is validated before either device is written.
                # One-second silence and eight-second/128-operation cycle caps.
                wa_keyboard.send(kfd, keyboard_packet(action['keys']) if action['keys'] else bytes(8))
                # dx/dy move with the held buttons still down; a plain move report would release them.
                mouse.send(mfd, mouse.packet(buttons=sum(BUTTONS[b] for b in action['buttons']),
                                             dx=action.get('dx', 0), dy=action.get('dy', 0)))
            else:
                perform(action, mfd, kfd, deadline=deadline)
            print('ACK ' + action['op'], flush=True)
        if not ended:
            raise TimeoutError('USB session operation limit reached')
    finally:
        try:
            release(mfd, kfd)
        finally:
            for fd in (mfd, kfd):
                if fd is not None:
                    os.close(fd)
    print(f'OK input-v{version}', flush=True)
