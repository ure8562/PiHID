"""Fixed commands, shared MA lock, one tap and confirmed release."""
import fcntl
import hashlib
import os
from pathlib import Path
import select
import signal
import sys

import mouse
import wa_keyboard

BRIDGE_REV_FILES = ('hid_protocol.py', 'hid_session.py', 'human_move.py', 'ssh_bridge.py')


def bridge_revision():
    """Short deterministic hash of installed bridge files (read-only, touches no HID)."""
    base = Path(__file__).resolve().parent
    digest = hashlib.sha256()
    for name in BRIDGE_REV_FILES:
        path = base / name
        digest.update(name.encode('ascii'))
        digest.update(b'\0')
        if path.is_file():
            digest.update(path.read_bytes().replace(b'\r\n', b'\n'))
        digest.update(b'\0')
    return digest.hexdigest()[:8]


def main():
    command = os.environ.get('SSH_ORIGINAL_COMMAND')
    if command == 'ma-hid-caps-v5':
        # Capability answer only: no HID device, lock or input is touched.
        print(f'CAPS input-v5 state-move glide rev={bridge_revision()}', flush=True)
        return
    if command not in ('ma-hid-click', 'ma-hid-key esc', 'ma-hid-ready', 'ma-hid-ready-v2', 'ma-hid-input-v2', 'ma-hid-ready-v3', 'ma-hid-input-v3', 'ma-hid-ready-v4', 'ma-hid-input-v4', 'ma-hid-ready-v5', 'ma-hid-input-v5'):
        raise RuntimeError('Unsupported HID command')
    info = mouse.status()
    if (info['state'], info['protocol'], info['report_length'], info['nodes']) != (
            'configured', '2', '4', wa_keyboard.expected_nodes()):
        raise RuntimeError('USB mouse is not ready')
    if command != 'ma-hid-click':
        wa_keyboard.require_ready()
    def interrupted(signum, frame):
        raise RuntimeError('HID command interrupted')
    for signum in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(signum, interrupted)
    with open(mouse.LOCK_PATH, 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if command in ('ma-hid-input-v2','ma-hid-input-v3','ma-hid-input-v4','ma-hid-input-v5'):
            import hid_session
            version=int(command[-1])
            print(f'READY input-v{version}', flush=True)
            return hid_session.run(version)
        print('READY input-v5' if command == 'ma-hid-ready-v5' else 'READY input-v4' if command == 'ma-hid-ready-v4' else 'READY input-v3' if command == 'ma-hid-ready-v3' else 'READY input-v2' if command == 'ma-hid-ready-v2' else 'READY input-v1' if command == 'ma-hid-ready' else 'READY', flush=True)
        if not select.select([sys.stdin], [], [], 3)[0]:
            raise TimeoutError('No input confirmation')
        confirmation = sys.stdin.readline(32).strip()
        if confirmation == 'CANCEL':
            return
        if command in ('ma-hid-ready', 'ma-hid-ready-v2','ma-hid-ready-v3','ma-hid-ready-v4','ma-hid-ready-v5'):
            raise RuntimeError('Readiness checks cannot send input')
        expected = 'CLICK' if command == 'ma-hid-click' else 'KEY esc'
        if confirmation != expected:
            raise RuntimeError('Input cancelled')
        path = '/dev/hidg0' if command == 'ma-hid-click' else str(wa_keyboard.NODE)
        fd = os.open(path, os.O_WRONLY | os.O_NONBLOCK)
        try:
            if command == 'ma-hid-click':
                mouse.click_report(fd)
            else:
                wa_keyboard.tap(fd)
        finally:
            os.close(fd)
        print('OK click' if command == 'ma-hid-click' else 'OK key esc', flush=True)


if __name__ == '__main__':
    main()
