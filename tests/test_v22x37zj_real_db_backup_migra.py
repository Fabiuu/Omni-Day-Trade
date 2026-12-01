"""v22x37zj (decisão registrada): um sqlite por conta; backup e migracao incluem
o <stem>-real.sqlite irmao (so se existir)."""
import sqlite3
import pytest
import scripts.run_backup as rb


def _mk(p, n):
    p.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(p)
    c.execute('create table order_intents(k, state)')
    c.executemany('insert into order_intents values(?,?)',
                  [(i, 'settled') for i in range(n)])
    c.commit()
    c.close()


def test_backup_inclui_real_irmao(tmp_path, monkeypatch):
    monkeypatch.setenv('OMNI_BACKUP_PASS', 'senha-de-teste-123456')
    root = tmp_path / 'root'
    _mk(root / 'a.sqlite', 2)
    _mk(root / 'a-real.sqlite', 1)
    drive = tmp_path / 'drive'
    drive.mkdir()
    visto = {}

    def espia(fontes, *a, **k):
        visto['f'] = [p.name for p in fontes]
        raise RuntimeError('parou')
    monkeypatch.setattr(rb, 'create_backup', espia)
    with pytest.raises(RuntimeError):
        rb.main(str(root), str(drive), ['a.sqlite'])
    assert visto['f'] == ['a.sqlite', 'a-real.sqlite']


def test_backup_sem_real_fica_igual(tmp_path, monkeypatch):
    monkeypatch.setenv('OMNI_BACKUP_PASS', 'senha-de-teste-123456')
    root = tmp_path / 'root'
    _mk(root / 'a.sqlite', 2)
    drive = tmp_path / 'drive'
    drive.mkdir()
    visto = {}

    def espia(fontes, *a, **k):
        visto['f'] = [p.name for p in fontes]
        raise RuntimeError('parou')
    monkeypatch.setattr(rb, 'create_backup', espia)
    with pytest.raises(RuntimeError):
        rb.main(str(root), str(drive), ['a.sqlite'])
    assert visto['f'] == ['a.sqlite']
