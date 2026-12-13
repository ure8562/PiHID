"""Root-only, backed-up deployer for PiHID (/opt/ma-hid-mouse)."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess

REPO_ROOT = Path(__file__).resolve().parent.parent
FIRMWARE_DIR = REPO_ROOT / 'firmware'
SYSTEMD_DIR = REPO_ROOT / 'systemd'

TARGET = Path('/opt/ma-hid-mouse')
DROPIN = Path('/etc/systemd/system/ma-hid-mouse.service.d/weeklyauto-keyboard.conf')
BACKUPS = Path('/var/backups/weeklyauto-hid')

ALL_FILES = (
    'mouse.py',
    'relay_mouse.py',
    'setup_mouse.py',
    'setup_input.py',
    'wa_keyboard.py',
    'ssh_bridge.py',
    'hid_session.py',
    'hid_protocol.py',
    'human_move.py',
    'test_reports.py',
)
BRIDGE_FILES = (
    'ssh_bridge.py',
    'hid_session.py',
    'hid_protocol.py',
    'human_move.py',
)
UNIT = '[Service]\nExecStart=\nExecStart=/usr/bin/python3 /opt/ma-hid-mouse/setup_input.py\n'


def run(*args):
    return subprocess.run(args, check=True, timeout=20)


def check_root_owned(path: Path):
    if path.is_symlink():
        raise RuntimeError(f'Symlink is not allowed: {path}')
    if path.exists():
        st = path.stat()
        if st.st_uid != 0 or st.st_mode & 0o022:
            raise RuntimeError(f'Path must be owned and writable only by root: {path}')


def stage_files(names):
    staged = {}
    for name in names:
        src = FIRMWARE_DIR / name
        if not src.is_file():
            raise RuntimeError(f'Missing firmware source: {src}')
        text = src.read_text(encoding='utf-8').replace('\r\n', '\n')
        compile(text, name, 'exec')
        staged[name] = text
    return staged


def prepare(names):
    if not TARGET.is_dir():
        raise RuntimeError(f'Target directory does not exist: {TARGET}')
    check_root_owned(TARGET)
    if not (TARGET / 'setup_mouse.py').is_file():
        raise RuntimeError('Existing MA mouse installation is required')
    for path in [TARGET / 'setup_mouse.py', *(TARGET / name for name in ALL_FILES), DROPIN]:
        check_root_owned(path)
    if DROPIN.exists() and DROPIN.read_text(encoding='utf-8').replace('\r\n', '\n') != UNIT:
        raise RuntimeError('Unrecognized service override; left unchanged')
    return stage_files(names)


def wait_for_mouse():
    program = """import mouse, time
deadline = time.monotonic() + 12
while time.monotonic() < deadline:
    try:
        info = mouse.status()
        if (info['state'], info['protocol'], info['report_length']) == ('configured', '2', '4'):
            break
    except OSError:
        pass
    time.sleep(.2)
else:
    raise RuntimeError('Restored USB mouse readiness timed out')
"""
    subprocess.run(['/usr/bin/python3', '-c', program], cwd=TARGET, check=True, timeout=15)


def create_backup(file_pool=ALL_FILES):
    backup = BACKUPS / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    backup.mkdir(parents=True, mode=0o700)
    existing = [name for name in file_pool if (TARGET / name).exists()]
    for name in existing:
        shutil.copy2(TARGET / name, backup / name)
    if DROPIN.exists():
        shutil.copy2(DROPIN, backup / 'override.conf')
    relay_active = subprocess.run(
        ['systemctl', 'is-active', '--quiet', 'ma-hid-relay.service']
    ).returncode == 0
    (backup / 'manifest.json').write_text(
        json.dumps({'files': existing, 'dropin': DROPIN.exists(), 'relay_active': relay_active}),
        encoding='utf-8',
    )
    return backup, existing, relay_active


def rollback_changed(changed, backup):
    for name in changed:
        dst = TARGET / name
        saved = backup / name
        if saved.exists():
            shutil.copy2(saved, dst)
        elif dst.exists():
            dst.unlink()


def restore(backup: Path):
    backup = backup.resolve()
    if backup.parent != BACKUPS.resolve() or not (backup / 'manifest.json').is_file():
        raise RuntimeError('Expected a backup made by this deployer')
    manifest = json.loads((backup / 'manifest.json').read_text(encoding='utf-8'))
    allowed = set(ALL_FILES) | {'relay_movement.py', 'human_move.py'}
    if not set(manifest['files']).issubset(allowed):
        raise RuntimeError('Invalid backup manifest')
    run('systemctl', 'stop', 'ma-hid-relay.service')
    run('systemctl', 'stop', 'ma-hid-mouse.service')
    for name in sorted(allowed):
        target = TARGET / name
        if name in manifest['files']:
            shutil.copy2(backup / name, target)
        elif target.exists() and name in ALL_FILES:
            target.unlink()
    if manifest['dropin']:
        DROPIN.parent.mkdir(parents=True, exist_ok=True)
        DROPIN.write_text((backup / 'override.conf').read_text(encoding='utf-8'), encoding='utf-8')
    else:
        DROPIN.unlink(missing_ok=True)
    run('systemctl', 'daemon-reload')
    run('systemctl', 'start', 'ma-hid-mouse.service')
    wait_for_mouse()
    if manifest['relay_active']:
        run('systemctl', 'start', 'ma-hid-relay.service')


def install_full():
    staged = prepare(ALL_FILES)
    backup, _, relay_active = create_backup(ALL_FILES)
    try:
        run('systemctl', 'stop', 'ma-hid-relay.service')
        run('systemctl', 'stop', 'ma-hid-mouse.service')
        for name, source in staged.items():
            target = TARGET / name
            target.write_bytes(source.encode('utf-8'))
            target.chmod(0o644)
            os.chown(target, 0, 0)
        DROPIN.parent.mkdir(parents=True, exist_ok=True)
        DROPIN.write_bytes(UNIT.encode('utf-8'))
        run('systemctl', 'daemon-reload')
        run('systemctl', 'start', 'ma-hid-mouse.service')
        subprocess.run(
            ['/usr/bin/python3', '-c', 'import wa_keyboard; wa_keyboard.wait_ready()'],
            cwd=TARGET, check=True, timeout=15,
        )
        if relay_active:
            run('systemctl', 'start', 'ma-hid-relay.service')
            run('systemctl', 'is-active', '--quiet', 'ma-hid-relay.service')
    except Exception:
        restore(backup)
        raise
    print(json.dumps({
        'installed': True,
        'bridge_only': False,
        'keyboard': '/dev/hidg1',
        'mouse': '/dev/hidg0',
        'backup': str(backup),
        'input_sent': False,
    }))


def install_bridge():
    """Update bridge files without unbinding USB gadget or restarting services."""
    import fcntl

    staged = prepare(BRIDGE_FILES)
    if not DROPIN.exists():
        raise RuntimeError('Install keyboard support first')
    subprocess.run(
        ['/usr/bin/python3', '-c', 'import wa_keyboard; wa_keyboard.require_ready()'],
        cwd=TARGET, check=True, timeout=15,
    )
    with open('/run/ma-hid-mouse.lock', 'a', encoding='utf-8') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        backup, _, _ = create_backup(ALL_FILES)
        changed = []
        try:
            for name in BRIDGE_FILES:
                target = TARGET / name
                changed.append(name)
                target.write_bytes(staged[name].encode('utf-8'))
                target.chmod(0o644)
                os.chown(target, 0, 0)
        except Exception:
            rollback_changed(changed, backup)
            raise
    print(json.dumps({
        'installed': True,
        'bridge_only': True,
        'usb_reconnected': False,
        'backup': str(backup),
        'input_sent': False,
    }))


def main():
    parser = argparse.ArgumentParser(description='Deploy PiHID firmware safely to /opt/ma-hid-mouse.')
    parser.add_argument('--rollback', type=Path, help='Restore a previous backup directory.')
    parser.add_argument('--bridge-only', action='store_true', help='Update bridge files without USB reconnect.')
    args = parser.parse_args()
    if hasattr(os, 'geteuid') and os.geteuid() != 0:
        parser.error('Run with sudo')
    if args.rollback:
        restore(args.rollback)
    elif args.bridge_only:
        install_bridge()
    else:
        install_full()


if __name__ == '__main__':
    main()
