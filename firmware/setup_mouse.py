#!/usr/bin/env python3
"""Configure this Pi's single USB gadget as an ordinary relative HID mouse."""
import argparse
import os
from pathlib import Path
import subprocess

GADGET = Path('/sys/kernel/config/usb_gadget/hidg')
# 5 buttons, signed relative X/Y and wheel; four bytes per report.
REPORT = bytes.fromhex(
    '05010902a1010901a10005091901290515002501950575018102'
    '95017503810305010930093109381581257f750895038106c0c0'
)


def remove():
    if not GADGET.exists():
        return
    functions = list((GADGET / 'functions').iterdir())
    if any(not p.name.startswith('hid.') for p in functions):
        raise RuntimeError('Unexpected non-HID function: leaving gadget unchanged')
    if (GADGET / 'UDC').read_text().strip():
        (GADGET / 'UDC').write_text('\n')
    for config in (GADGET / 'configs').iterdir():
        for child in config.iterdir():
            if child.is_symlink():
                child.unlink()
        for language in (config / 'strings').iterdir():
            language.rmdir()
        config.rmdir()
    for function in functions:
        function.rmdir()
    for language in (GADGET / 'strings').iterdir():
        language.rmdir()
    GADGET.rmdir()


def configure():
    subprocess.run(['modprobe', 'libcomposite'], check=True)
    controllers = list(Path('/sys/class/udc').iterdir())
    if len(controllers) != 1:
        raise RuntimeError('Expected exactly one USB device controller')
    remove()
    GADGET.mkdir()
    # Linux gadget example identifiers; explicit product strings, not a Logitech receiver.
    values = {'idVendor': '0x1d6b', 'idProduct': '0x0104',
              'bcdDevice': '0x0101', 'bcdUSB': '0x0200'}
    for name, value in values.items():
        (GADGET / name).write_text(value)
    strings = GADGET / 'strings/0x409'
    strings.mkdir()
    serial = Path('/proc/device-tree/serial-number').read_text().strip('\0\n')
    for name, value in {'manufacturer': 'MA Raspberry Pi',
                        'product': 'MA USB Mouse',
                        'serialnumber': 'MA-MOUSE-' + serial}.items():
        (strings / name).write_text(value)
    config = GADGET / 'configs/c.1'
    config.mkdir()
    # Preserve the former gadget's bus-power declaration; wiring is unchanged.
    (config / 'bmAttributes').write_text('0x80')
    (config / 'MaxPower').write_text('200')
    function = GADGET / 'functions/hid.mouse'
    function.mkdir()
    for name, value in {'protocol': '2', 'subclass': '1', 'report_length': '4'}.items():
        (function / name).write_text(value)
    (function / 'report_desc').write_bytes(REPORT)
    (config / 'hid.mouse').symlink_to(function)
    (GADGET / 'UDC').write_text(controllers[0].name)
    print('Configured MA USB Mouse; five buttons, wheel, four-byte relative reports')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['configure', 'disconnect', 'remove'])
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error('Run with sudo')
    if args.action == 'configure':
        configure()
    elif args.action == 'remove':
        remove()
    elif GADGET.exists() and (GADGET / 'UDC').read_text().strip():
        (GADGET / 'UDC').write_text('\n')


if __name__ == '__main__':
    main()
