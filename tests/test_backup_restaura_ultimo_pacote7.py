import sqlite3
import time

import pytest

from engine.ops.backup import create_backup

PASS = 'senha-de-teste-longa'


def _mk(root, epoch):
    db = root / 'omni.db'
    c = sqlite3.connect(db)
    c.execute('create table if not exists t(a)')
    c.execute('insert into t values (1)')
    c.commit()
    c.close()
    out = root / 'backups'
    out.mkdir(exist_ok=True)
    return create_backup([db], root, out, now=epoch, destination='local')


def _mod():
    from scripts import backup_restaura_ultimo as m
    return m


def test_restaura_o_mais_recente_em_pasta_isolada_e_apaga(tmp_path, monkeypatch):
    monkeypatch.setenv('OMNI_BACKUP_PASS', PASS)
    t = int(time.time())
    _mk(tmp_path, t - 7200)
    _mk(tmp_path, t - 3600)
    m = _mod()
    antes = sorted(p.name for p in (tmp_path / 'backups').iterdir())
    r = m.restaura_ultimo(tmp_path, now=t)
    assert r['ok'] and r['backup'] == 'backup-%d.enc' % (t - 3600)
    assert r['total'] >= 1 and all(len(a['sha256']) == 64 for a in r['arquivos'])
    assert 'conteudo' not in str(r)
    assert sorted(p.name for p in (tmp_path / 'backups').iterdir()) == antes


def test_sem_senha_no_ambiente_recusa(tmp_path, monkeypatch):
    monkeypatch.setenv('OMNI_BACKUP_PASS', PASS)
    _mk(tmp_path, int(time.time()) - 10)
    monkeypatch.delenv('OMNI_BACKUP_PASS')
    with pytest.raises(ValueError):
        _mod().restaura_ultimo(tmp_path)


def test_sem_backup_recusa(tmp_path, monkeypatch):
    monkeypatch.setenv('OMNI_BACKUP_PASS', PASS)
    (tmp_path / 'backups').mkdir()
    with pytest.raises(ValueError):
        _mod().restaura_ultimo(tmp_path)
