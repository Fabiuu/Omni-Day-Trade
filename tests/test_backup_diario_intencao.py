"""Intencao duravel (.attempt) no run_backup_daily canonico."""
import pytest

import scripts.run_backup_daily as rbd
from engine.ops.backup_durable import PairStateUnknown
from engine.ops.backup_schedule import attempt_path, pending_attempt


def _roda(tmp_path, monkeypatch, fake):
    monkeypatch.setattr(rbd, 'run_backup', fake)
    monkeypatch.setattr(rbd, 'prune_old_backups',
                        lambda *a, **k: {'deleted': [], 'apagaria': []})
    root = tmp_path / 'root'
    root.mkdir()
    marker = root / 'backups' / '.daily_marker'
    rbd.main(str(root), str(tmp_path / 'drive'), ['x'], once=True)
    return marker


def test_intencao_existe_durante_o_backup_e_sai_no_sucesso(tmp_path, monkeypatch):
    visto = {}

    def fake(root, drive, sources, **k):
        visto['antes'] = pending_attempt(tmp_path / 'root' / 'backups' / '.daily_marker')

    marker = _roda(tmp_path, monkeypatch, fake)
    assert visto['antes'] is True
    assert not attempt_path(marker).exists()
    assert marker.exists()


def test_falha_comum_remove_a_intencao(tmp_path, monkeypatch):
    def fake(*a, **k):
        raise OSError('disco')

    with pytest.raises(OSError):
        _roda(tmp_path, monkeypatch, fake)
    assert not attempt_path(tmp_path / 'root' / 'backups' / '.daily_marker').exists()


def test_estado_incerto_mantem_a_intencao_e_dono_vivo_bloqueia_o_proximo(tmp_path, monkeypatch):
    def fake(*a, **k):
        raise PairStateUnknown('par')

    with pytest.raises(PairStateUnknown):
        _roda(tmp_path, monkeypatch, fake)
    marker = tmp_path / 'root' / 'backups' / '.daily_marker'
    assert attempt_path(marker).exists()
    chamado = []
    monkeypatch.setattr(rbd, 'run_backup', lambda *a, **k: chamado.append(1))
    with pytest.raises(RuntimeError, match='owner_alive'):
        rbd.main(str(tmp_path / 'root'), str(tmp_path / 'drive'), ['x'], once=True)
    assert chamado == []
