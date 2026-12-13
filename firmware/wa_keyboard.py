"""Boot keyboard reports for the existing MA composite USB gadget.

Descriptor layout: Linux USB HID gadget documentation (63 byte boot keyboard).
Network access permits one bounded Esc tap, never arbitrary text or modifiers.
"""
import os
from pathlib import Path
import select
import stat
import time

GADGET = Path('/sys/kernel/config/usb_gadget/hidg')
NODE = Path('/dev/hidg1')
REPORT = bytes.fromhex(
    '05010906a101050719e029e715002501750195088102'
    '950175088103950575010508190129059102950175039103'
    '95067508150025650507190029658100c0'
)


def keyboard_configured():
    try:
        function = GADGET / 'functions/hid.keyboard'
        return (function / 'protocol').read_text().strip() == '1' and (
            function / 'subclass').read_text().strip() == '1' and (
            function / 'report_length').read_text().strip() == '8' and (
            function / 'report_desc').read_bytes() == REPORT and stat.S_ISCHR(NODE.stat().st_mode)
    except OSError:
        return False


def expected_nodes():
    # Preserve the old strict mouse checks, allowing only our verified keyboard.
    return ['/dev/hidg0', '/dev/hidg1'] if keyboard_configured() else ['/dev/hidg0']


def require_ready():
    udc = (GADGET / 'UDC').read_text().strip()
    if not udc or (Path('/sys/class/udc') / udc / 'state').read_text().strip() != 'configured' or not keyboard_configured():
        raise RuntimeError('USB keyboard is not configured')


def wait_ready(timeout=12):
    """Creating hidg1 precedes host enumeration; wait for the complete state."""
    deadline = time.monotonic() + timeout
    last_error = None
    while time.monotonic() < deadline:
        try:
            require_ready()
            return
        except (OSError, RuntimeError) as exc:
            last_error = exc
        time.sleep(.2)
    raise RuntimeError('USB keyboard readiness timed out') from last_error


def packet(key=None):
    if key not in (None, 'esc'):
        raise ValueError('Only esc is supported')
    return bytes([0, 0, 0x29 if key else 0, 0, 0, 0, 0, 0])


def send(fd, data):
    if not select.select([], [fd], [], 1)[1]:
        raise TimeoutError('USB host is not reading keyboard reports')
    if os.write(fd, data) != len(data):
        raise OSError('Incomplete keyboard report')


def tap(fd, key='esc'):
    report = packet(key)  # Validate before any report, including release.
    try:
        send(fd, report)
        time.sleep(.08)
    finally:
        send(fd, packet())
