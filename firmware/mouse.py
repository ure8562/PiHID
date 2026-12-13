#!/usr/bin/env python3
"""Local, root-only HID mouse commands. No network listener or stored credentials."""
import argparse
import fcntl
import json
import os
import wa_keyboard
from pathlib import Path
import select
import stat
import struct
import time

GADGET = Path('/sys/kernel/config/usb_gadget/hidg')
LOCK_PATH = '/run/ma-hid-mouse.lock'
BUTTONS = {'left': 1, 'right': 2, 'middle': 4, 'back': 8, 'forward': 16}


def packet(buttons=0, dx=0, dy=0, wheel=0):
    if not 0 <= buttons <= 31 or any(not -127 <= v <= 127 for v in (dx, dy, wheel)):
        raise ValueError('Invalid mouse report')
    return struct.pack('Bbbb', buttons, dx, dy, wheel)


def status():
    function = GADGET / 'functions/hid.mouse'
    udc = (GADGET / 'UDC').read_text().strip()
    return {'udc': udc,
            'state': (Path('/sys/class/udc') / udc / 'state').read_text().strip() if udc else 'unbound',
            'protocol': (function / 'protocol').read_text().strip(),
            'report_length': (function / 'report_length').read_text().strip(),
            'nodes': sorted(str(p) for p in Path('/dev').glob('hidg*'))}


def send(fd, data):
    if not select.select([], [fd], [], 1.0)[1]:
        raise TimeoutError('USB host is not reading mouse reports')
    if os.write(fd, data) != len(data):
        raise OSError('Incomplete HID write')


def click_report(fd, button='left', hold_ms=80):
    """Caller must own LOCK_PATH for the entire click, including release."""
    if button not in BUTTONS or not 20 <= hold_ms <= 500:
        raise ValueError('Invalid click')
    try:
        send(fd, packet(buttons=BUTTONS[button]))
        time.sleep(hold_ms / 1000)
    finally:
        send(fd, packet())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    sub.add_parser('status')
    move = sub.add_parser('move')
    move.add_argument('dx', type=int)
    move.add_argument('dy', type=int)
    click = sub.add_parser('click')
    click.add_argument('button', choices=list(BUTTONS), default='left', nargs='?')
    click.add_argument('--hold-ms', type=int, default=80)
    sub.add_parser('release')
    args = parser.parse_args()
    if args.action == 'move' and max(abs(args.dx), abs(args.dy)) > 4096:
        parser.error('Movement is limited to 4096 units per axis')
    if args.action == 'click' and not 20 <= args.hold_ms <= 500:
        parser.error('Hold time must be between 20 and 500 ms')
    info = status()
    if args.action == 'status':
        print(json.dumps(info))
        return
    if os.geteuid() != 0:
        parser.error('Run with sudo')
    if info['state'] != 'configured' or info['protocol'] != '2' or info['report_length'] != '4':
        raise RuntimeError('USB mouse is not configured by the host')
    if info['nodes'] != wa_keyboard.expected_nodes() or not stat.S_ISCHR(os.stat('/dev/hidg0').st_mode):
        raise RuntimeError('Unexpected HID device nodes; refusing input')
    with open(LOCK_PATH, 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fd = os.open('/dev/hidg0', os.O_WRONLY | os.O_NONBLOCK)
        try:
            send(fd, packet())
            if args.action == 'move':
                dx, dy = args.dx, args.dy
                while dx or dy:
                    sx, sy = max(-127, min(127, dx)), max(-127, min(127, dy))
                    send(fd, packet(dx=sx, dy=sy))
                    dx, dy = dx - sx, dy - sy
                    time.sleep(0.01)
            elif args.action == 'click':
                click_report(fd, args.button, args.hold_ms)
        finally:
            os.close(fd)
    print('OK', args.action)


if __name__ == '__main__':
    main()
