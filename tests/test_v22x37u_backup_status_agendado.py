"""v22x37u: estado do backup p/ painel + daily com rotacao e estado."""
import json
import time
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from engine.api.painel_estatico import add_painel_estatico
from engine.ops import backup_status
from scripts import run_backup_daily as runner


def test_status_ok_falha_e_atraso(tmp_path):
    assert backup_status.ler(tmp_path)['estado'] == 'sem_backup'
    backup_status.registra(tmp_path, ok=True, now=1000)
    assert backup_status.ler(tmp_path, now=2000)['estado'] == 'ok'
    assert backup_status.ler(tmp_path, now=1000 + 40 * 3600)['alerta'] is True
    d = backup_status.registra(tmp_path, ok=False, now=3000,
                               erro='ValueError')
    assert d['estado'] == 'falhou' and d['ultimo_ok_ts'] == 1000
    assert d['falhas_seguidas'] == 1
    blob = (tmp_path / 'backup-status.json').read_text()
    assert set(json.loads(blob)) == {
        'estado', 'ultima_tentativa_ts', 'ultimo_ok_ts', 'falhas_seguidas',
        'erro_classe'}
    # texto livre de erro nunca vira classe
    d = backup_status.registra(tmp_path, ok=False, now=4000,
                               erro='senha=abc def')
    assert d['erro_classe'] == 'Erro'


def test_rota_painel_backup_status(tmp_path):
    app = FastAPI()
    add_painel_estatico(app, forex_root=tmp_path)
    c = TestClient(app)
    assert c.get('/api/backup/status').json()['estado'] == 'sem_backup'
    backup_status.registra(tmp_path, ok=False, now=int(time.time()),
                           erro='OSError')
    j = c.get('/api/backup/status').json()
    assert j['estado'] == 'falhou' and j['alerta'] is True
    assert j['erro_classe'] == 'OSError'


def _setup(monkeypatch, calls):
    @contextmanager
    def slot(*a, **kw):
        yield SimpleNamespace(due=True, done=lambda: calls.append('done'))
    monkeypatch.setattr(runner, 'daily_slot', slot)
    monkeypatch.setattr(runner.time, 'sleep',
                        lambda *a: pytest.fail('no sleep'))
    monkeypatch.setattr(
        runner, 'rotaciona_backups',
        lambda f, **k: calls.append('rota') or {'deleted': []})


def test_daily_work_root_registra_ok_e_rotaciona(tmp_path, monkeypatch):
    calls = []
    _setup(monkeypatch, calls)
    monkeypatch.setattr(runner, 'run_backup',
                        lambda *a, **k: calls.append('backup'))
    wr = tmp_path / 'wr'
    runner.main(tmp_path, tmp_path / 'drive', [], once=True, work_root=wr)
    assert calls[:2] == ['backup', 'done'] and calls.count('rota') == 2
    assert backup_status.ler(wr)['estado'] == 'ok'


def test_daily_work_root_falha_registra_e_nao_rotaciona(tmp_path, monkeypatch):
    calls = []
    _setup(monkeypatch, calls)

    def falha(*a, **k):
        raise ValueError('segredo-x')
    monkeypatch.setattr(runner, 'run_backup', falha)
    wr = tmp_path / 'wr'
    with pytest.raises(ValueError):
        runner.main(tmp_path, tmp_path / 'drive', [], once=True, work_root=wr)
    assert calls == []
    d = backup_status.ler(wr)
    assert d['estado'] == 'falhou' and d['erro_classe'] == 'ValueError'
    assert 'segredo' not in (wr / 'backup-status.json').read_text()
