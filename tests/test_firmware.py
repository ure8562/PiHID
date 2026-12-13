"""Standalone unit tests for PiHID firmware protocol and deployer."""
from pathlib import Path
import sys

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / 'firmware'))
sys.path.insert(0, str(REPO_ROOT / 'scripts'))

import deploy
import hid_protocol


def test_firmware_files_compile():
    staged = deploy.stage_files(deploy.ALL_FILES)
    assert set(staged) == set(deploy.ALL_FILES)
    assert 'hid_protocol.py' in staged
    assert 'ssh_bridge.py' in staged


def test_protocol_validates_basic_actions():
    assert hid_protocol.validate({'op': 'move', 'dx': 10, 'dy': -5}) == {'op': 'move', 'dx': 10, 'dy': -5}
    assert hid_protocol.validate({'op': 'click', 'button': 'left', 'hold_ms': 80})['op'] == 'click'
    assert hid_protocol.validate_state({'op': 'state', 'keys': ['w'], 'buttons': [], 'dx': 12, 'dy': 0})['dx'] == 12


def test_protocol_rejects_invalid_inputs():
    with pytest.raises(ValueError):
        hid_protocol.validate({'op': 'move', 'dx': True, 'dy': 0})
    with pytest.raises(ValueError):
        hid_protocol.validate({'op': 'move', 'dx': 128, 'dy': 0})
    with pytest.raises(ValueError):
        hid_protocol.validate({'op': 'unknown'})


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
