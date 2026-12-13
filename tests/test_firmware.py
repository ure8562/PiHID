"""Standalone unit tests for PiHID firmware protocol, session glide, bridge caps, and deployer."""
import io
import json
import os
from pathlib import Path
import re
import struct
import sys
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / 'firmware'))
sys.path.insert(0, str(REPO_ROOT / 'scripts'))
sys.modules.setdefault('fcntl', SimpleNamespace(LOCK_EX=1, LOCK_NB=2, flock=lambda *a: None))

import deploy
import hid_protocol
import hid_session
import ssh_bridge


def test_firmware_files_compile():
    staged = deploy.stage_files(deploy.ALL_FILES)
    assert set(staged) == set(deploy.ALL_FILES)
    assert {'hid_protocol.py', 'hid_session.py', 'human_move.py', 'ssh_bridge.py'}.issubset(staged)
    assert 'human_move.py' in deploy.BRIDGE_FILES


def test_protocol_validates_basic_and_glide_actions():
    assert hid_protocol.validate({'op': 'move', 'dx': 10, 'dy': -5}) == {'op': 'move', 'dx': 10, 'dy': -5}
    assert hid_protocol.validate({'op': 'click', 'button': 'left', 'hold_ms': 80})['op'] == 'click'
    assert hid_protocol.validate({'op': 'glide', 'dx': 420, 'dy': -180, 'duration_ms': 240}) == {
        'op': 'glide', 'dx': 420, 'dy': -180, 'duration_ms': 240,
    }
    assert hid_protocol.validate_state({'op': 'state', 'keys': ['w'], 'buttons': [], 'dx': 12, 'dy': 0})['dx'] == 12


@pytest.mark.parametrize('bad', [
    {'op': 'move', 'dx': True, 'dy': 0},
    {'op': 'move', 'dx': 128, 'dy': 0},
    {'op': 'unknown'},
    {'op': 'glide', 'dx': 0, 'dy': 0, 'duration_ms': 120},
    {'op': 'glide', 'dx': 4097, 'dy': 0, 'duration_ms': 120},
    {'op': 'glide', 'dx': 100, 'dy': 0, 'duration_ms': 39},
    {'op': 'glide', 'dx': 100, 'dy': 0, 'duration_ms': 451},
    {'op': 'glide', 'dx': True, 'dy': 10, 'duration_ms': 120},
    {'op': 'glide', 'dx': 100, 'dy': 0, 'duration_ms': 120, 'extra': 1},
])
def test_protocol_rejects_invalid_inputs(bad):
    with pytest.raises(ValueError):
        hid_protocol.validate(bad)


def test_glide_perform_sends_zero_button_packets_summing_to_target(monkeypatch):
    writes = []
    monkeypatch.setattr(hid_session.mouse, 'send', lambda fd, pkt: writes.append(('mouse', pkt)))
    monkeypatch.setattr(hid_session.wa_keyboard, 'send', lambda fd, pkt: writes.append(('key', pkt)))
    monkeypatch.setattr(hid_session, '_wait_interruptible', lambda s: None)

    hid_session.perform({'op': 'glide', 'dx': 320, 'dy': -140, 'duration_ms': 180}, 1, 2,
                        deadline=hid_session.time.monotonic() + 5.0)

    mouse_packets = [struct.unpack('Bbbb', pkt) for kind, pkt in writes[:-2] if kind == 'mouse']
    assert mouse_packets
    assert all(btn == 0 and wheel == 0 for btn, _, _, wheel in mouse_packets)
    assert sum(dx for _, dx, _, _ in mouse_packets) == 320
    assert sum(dy for _, _, dy, _ in mouse_packets) == -140
    assert writes[-2:] == [('mouse', bytes(4)), ('key', bytes(8))]


def test_glide_refuses_when_session_deadline_is_too_short(monkeypatch):
    writes = []
    monkeypatch.setattr(hid_session.mouse, 'send', lambda fd, pkt: writes.append(pkt))
    monkeypatch.setattr(hid_session.wa_keyboard, 'send', lambda fd, pkt: writes.append(pkt))
    now = hid_session.time.monotonic()
    with pytest.raises(TimeoutError):
        hid_session.perform({'op': 'glide', 'dx': 200, 'dy': 0, 'duration_ms': 300}, 1, 2, deadline=now + 0.35)
    assert writes == []


def test_glide_aborts_and_releases_on_stdin_interrupt(monkeypatch):
    writes = []
    monkeypatch.setattr(hid_session.mouse, 'send', lambda fd, pkt: writes.append(('mouse', pkt)))
    monkeypatch.setattr(hid_session.wa_keyboard, 'send', lambda fd, pkt: writes.append(('key', pkt)))
    monkeypatch.setattr(hid_session.human_move, 'generate_steps',
                        lambda dx, dy, ms: [(10, 0, 0.05), (10, 0, 0.05), (10, 0, 0.05)])

    def interrupt(_seconds):
        raise RuntimeError('USB glide interrupted')

    monkeypatch.setattr(hid_session, '_wait_interruptible', interrupt)
    with pytest.raises(RuntimeError, match='interrupted'):
        hid_session.perform({'op': 'glide', 'dx': 30, 'dy': 0, 'duration_ms': 150}, 1, 2,
                            deadline=hid_session.time.monotonic() + 5.0)
    # Only the first step was sent before interruption, followed by guaranteed mouse+key release.
    assert len(writes) == 3
    assert writes[-2:] == [('mouse', bytes(4)), ('key', bytes(8))]


def test_run_v5_counts_glide_as_single_operation_and_acks(monkeypatch, capsys):
    wire = io.StringIO(
        json.dumps({'op': 'glide', 'dx': 80, 'dy': -40, 'duration_ms': 100}) + '\n'
        + json.dumps({'op': 'end'}) + '\n'
    )
    writes = []
    closed = []
    monkeypatch.setattr(hid_session.sys, 'stdin', wire)
    monkeypatch.setattr(hid_session.select, 'select', lambda r, w, x, t: (r, [], []))
    monkeypatch.setattr(hid_session.os, 'O_NONBLOCK', 0, raising=False)
    monkeypatch.setattr(hid_session.os, 'open', lambda path, flags: 1 if path == '/dev/hidg0' else 2)
    monkeypatch.setattr(hid_session.os, 'close', closed.append)
    monkeypatch.setattr(hid_session.mouse, 'send', lambda fd, pkt: writes.append(('mouse', pkt)))
    monkeypatch.setattr(hid_session.wa_keyboard, 'send', lambda fd, pkt: writes.append(('key', pkt)))
    monkeypatch.setattr(hid_session, '_wait_interruptible', lambda s: None)

    hid_session.run(version=5)
    assert capsys.readouterr().out.splitlines() == ['ACK glide', 'OK input-v5']
    assert closed == [1, 2]


def test_ssh_bridge_caps_reports_glide_and_revision(monkeypatch, capsys):
    monkeypatch.setenv('SSH_ORIGINAL_COMMAND', 'ma-hid-caps-v5')
    monkeypatch.setattr(ssh_bridge.mouse, 'status', lambda: (_ for _ in ()).throw(AssertionError('must not touch HID')))
    ssh_bridge.main()
    out = capsys.readouterr().out.strip()
    tokens = out.split()
    assert tokens[:4] == ['CAPS', 'input-v5', 'state-move', 'glide']
    assert len(tokens) == 5 and re.fullmatch(r'rev=[0-9a-f]{8}', tokens[4])


def test_rollback_changed_restores_existing_and_unlinks_new(tmp_path, monkeypatch):
    target = tmp_path / 'opt'
    backup = tmp_path / 'backup'
    target.mkdir()
    backup.mkdir()
    (backup / 'ssh_bridge.py').write_text('old-bridge', encoding='utf-8')
    (target / 'ssh_bridge.py').write_text('new-bridge', encoding='utf-8')
    (target / 'human_move.py').write_text('brand-new-file', encoding='utf-8')

    monkeypatch.setattr(deploy, 'TARGET', target)
    deploy.rollback_changed(['ssh_bridge.py', 'human_move.py'], backup)

    assert (target / 'ssh_bridge.py').read_text(encoding='utf-8') == 'old-bridge'
    assert not (target / 'human_move.py').exists()
