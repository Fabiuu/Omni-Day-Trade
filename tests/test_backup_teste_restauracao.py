"""Aceite de restauracao em pasta temporaria: igual ao original e sem sobras."""
import sqlite3

import pytest

from scripts import backup_teste_restauracao as BTR


@pytest.fixture(autouse=True)
def _senha(monkeypatch):
    monkeypatch.setenv('OMNI_BACKUP_PASS', 'senha-de-teste-longa-123')


def _root(tmp_path):
    (tmp_path / 'd').mkdir()
    db = tmp_path / 'd' / 'a.db'
    c = sqlite3.connect(db)
    c.execute('create table t(x)')
    c.executemany('insert into t values (?)', [(i,) for i in range(7)])
    c.commit()
    c.close()
    (tmp_path / 'd' / 'a.json').write_text('{"k": 1}')
    return tmp_path


def test_restauracao_igual_e_sem_sobras(tmp_path):
    r = _root(tmp_path)
    out = BTR.testa_restauracao(r, ['d/a.db', 'd/a.json'], now=1700000000)
    assert out['ok'] is True
    assert [a['rel'] for a in out['arquivos']] == ['d/a.db', 'd/a.json']
    assert all(a['igual'] and len(a['sha256']) == 64 for a in out['arquivos'])
    assert len(out['enc_sha256']) == 64
    assert not list((r / 'backups').glob('_teste_restauracao_*'))


def test_fonte_inexistente_falha_e_limpa(tmp_path):
    r = _root(tmp_path)
    with pytest.raises(Exception):
        BTR.testa_restauracao(r, ['d/nao_existe.json'], now=1700000001)
    assert not list((r / 'backups').glob('_teste_restauracao_*'))


def test_sem_senha_no_ambiente_nao_cria_nada(tmp_path, monkeypatch):
    monkeypatch.delenv('OMNI_BACKUP_PASS')
    r = _root(tmp_path)
    with pytest.raises(ValueError):
        BTR.testa_restauracao(r, ['d/a.json'], now=1700000002)
    assert not list((r / 'backups').glob('_teste_restauracao_*'))


def test_senha_vem_so_do_ambiente_nunca_do_credential_manager(tmp_path, monkeypatch):
    import engine.application.windows_credential as W
    import engine.ops.backup as B
    monkeypatch.setattr(W, 'ler_credencial', lambda alvo: 'outra-senha-gravada-999')
    r = _root(tmp_path)
    vistas = []
    real = BTR._senha_so_do_ambiente

    def _spy():
        pw = real()
        vistas.append(pw)
        return pw
    monkeypatch.setattr(BTR, '_senha_so_do_ambiente', _spy)
    out = BTR.testa_restauracao(r, ['d/a.json'], now=1700000003)
    assert out['ok'] is True
    assert vistas and set(vistas) == {'senha-de-teste-longa-123'}
    assert B._password.__name__ == '_password'     # restaurada ao final


def test_script_nao_tem_argumento_nem_arquivo_de_senha():
    from pathlib import Path
    fonte = Path(BTR.__file__).read_text(encoding='utf-8')
    assert '--pass' not in fonte and 'password-file' not in fonte
