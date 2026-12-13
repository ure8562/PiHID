"""Configure mouse first, then add a boot keyboard; roll back on bind failure."""
import os

import setup_mouse
import wa_keyboard


def configure():
    if os.geteuid() != 0:
        raise RuntimeError('Run with sudo')
    setup_mouse.configure()
    gadget = setup_mouse.GADGET
    controller = (gadget / 'UDC').read_text().strip()
    if not controller or set(p.name for p in (gadget / 'functions').iterdir()) != {'hid.mouse'}:
        raise RuntimeError('Unexpected mouse gadget')
    function = gadget / 'functions/hid.keyboard'
    link = gadget / 'configs/c.1/hid.keyboard'
    (gadget / 'UDC').write_text('\n')
    try:
        function.mkdir()
        for name, value in {'protocol': '1', 'subclass': '1', 'report_length': '8'}.items():
            (function / name).write_text(value)
        (function / 'report_desc').write_bytes(wa_keyboard.REPORT)
        link.symlink_to(function)
        (gadget / 'UDC').write_text(controller)
    except Exception:
        # Restore the original, known mouse descriptor and binding.
        setup_mouse.configure()
        raise


if __name__ == '__main__':
    configure()
