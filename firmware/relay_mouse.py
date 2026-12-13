#!/usr/bin/env python3
"""Relay a physical five-button mouse and wheel, sharing USB output with MA."""
import argparse
import fcntl
import json
import os
import wa_keyboard
from pathlib import Path
import select
import signal
import struct
import time

import mouse
import setup_mouse

BUTTON_CODES = {272: 1, 273: 2, 274: 4, 275: 8, 276: 16}


class Reports:
    def __init__(self):
        self.buttons = self.previous = 0
        self.dx = self.dy = self.wheel = 0

    def feed(self, kind, code, value):
        if kind == 1 and code in BUTTON_CODES and value in (0, 1):
            bit = BUTTON_CODES[code]
            self.buttons = self.buttons | bit if value else self.buttons & ~bit
        elif kind == 2:
            if code == 0:
                self.dx += value
            elif code == 1:
                self.dy += value
            elif code == 8:  # REL_WHEEL; ignore duplicate high-resolution events.
                self.wheel += value
        elif kind == 0 and code == 3:
            # Never continue with potentially stuck buttons after lost events.
            raise RuntimeError('Input events lost; stopping and releasing buttons')
        elif kind == 0 and code == 0:
            result = []
            while (self.dx or self.dy or self.wheel or self.buttons != self.previous):
                x, y, w = (max(-127, min(127, n)) for n in (self.dx, self.dy, self.wheel))
                result.append(mouse.packet(self.buttons, x, y, w))
                self.previous = self.buttons
                self.dx -= x
                self.dy -= y
                self.wheel -= w
            return result
        return []


class RelayOutput:
    """Hold the shared lock only during writes or a physical button gesture."""
    def __init__(self, lock, fd):
        self.lock, self.fd = lock, fd
        self.locked = self.suppressed = False

    def unlock(self):
        if self.locked:
            fcntl.flock(self.lock, fcntl.LOCK_UN)
            self.locked = False

    def emit(self, packets, buttons):
        if not packets:
            return 0
        if not self.locked:
            try:
                fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.locked = True
            except BlockingIOError:
                self.suppressed = True
                return 0
        if self.suppressed:
            # Discard a gesture begun during MA, until every button is up.
            if not buttons:
                self.suppressed = False
            self.unlock()
            return 0
        try:
            for packet in packets:
                mouse.send(self.fd, packet)
            return len(packets)
        finally:
            if not buttons:
                self.unlock()

    def close(self):
        if self.locked:
            try:
                mouse.send(self.fd, mouse.packet())
            finally:
                self.unlock()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device', required=True)
    parser.add_argument('--seconds', type=int, default=120, help='0: continuous; 1-300: timed test')
    args = parser.parse_args()
    if not 0 <= args.seconds <= 300:
        parser.error('Duration must be 0 (continuous) or 1-300 seconds')
    device = Path(args.device).resolve()
    if device.parent != Path('/dev/input') or not device.name.startswith('event'):
        parser.error('Expected an input event device')
    sysfs = Path('/sys/class/input') / device.name / 'device'
    relative = int((sysfs / 'capabilities/rel').read_text().replace(' ', '').strip(), 16)
    if relative & 3 != 3:
        parser.error('Input device must support relative X/Y')
    info = mouse.status()
    if (info['state'], info['protocol'], info['report_length'], info['nodes']) != (
            'configured', '2', '4', wa_keyboard.expected_nodes()):
        raise RuntimeError('USB mouse is not ready')
    if (mouse.GADGET / 'functions/hid.mouse/report_desc').read_bytes() != setup_mouse.REPORT:
        raise RuntimeError('Five-button USB descriptor is not installed')
    running = True

    def stop(signum, frame):
        nonlocal running
        running = False

    for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(signum, stop)
    events = struct.Struct('@llHHi')
    reports = Reports()
    count = 0
    with open('/run/ma-hid-relay.lock', 'a') as instance, open(mouse.LOCK_PATH, 'a') as lock:
        fcntl.flock(instance, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with open(device, 'rb', buffering=0) as source:
            fd = os.open('/dev/hidg0', os.O_WRONLY | os.O_NONBLOCK)
            output = RelayOutput(lock, fd)
            try:
                print(json.dumps({'ready': True, 'name': (sysfs / 'name').read_text().strip(),
                                  'seconds': args.seconds, 'mode': 'five-buttons-and-wheel'}), flush=True)
                deadline = time.monotonic() + args.seconds if args.seconds else float('inf')
                while running and time.monotonic() < deadline:
                    if not select.select([source], [], [], .1)[0]:
                        continue
                    data = source.read(events.size)
                    if len(data) != events.size:
                        raise RuntimeError('Physical mouse disconnected')
                    _, _, kind, code, value = events.unpack(data)
                    count += output.emit(reports.feed(kind, code, value), reports.buttons)
                    if (kind == 1 and code in BUTTON_CODES) or (kind == 2 and code == 8):
                        print(json.dumps({'input_type': kind, 'code': code, 'value': value}), flush=True)
                print(json.dumps({'done': True, 'reports': count}), flush=True)
            finally:
                try:
                    output.close()
                finally:
                    os.close(fd)


if __name__ == '__main__':
    main()
