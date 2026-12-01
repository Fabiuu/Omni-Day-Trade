import datetime as dt

import pytest

from engine.ops.backup import create_backup
from engine.ops.backup_rotacao import escolhe_mantidos, rotaciona_backups

PASS = 'senha-de-teste-longa'
DAY = 86400
# 2026-11-26 12:30 UTC
NOW = int(dt.datetime(2026, 11, 26, 12, 30, tzinfo=dt.timezone.utc).timestamp())


def _mk(root, epoch, monkeypatch):
    monkeypatch.setenv('OMNI_BACKUP_PASS', PASS)
    src = root / ('data-%d.json' % epoch)
    src.write_text('{}')
    out = root / 'backups'
    out.mkdir(exist_ok=True)
    return create_backup([src], root, out, now=epoch, destination='local')


def _encs(folder):
    return sorted(int(p.name[7:-4]) for p in folder.glob('backup-*.enc')
                  if p.name[7:-4].isdigit())


def test_escolha_pura_7_diarios_4_semanais():
    criados = [(NOW - i * DAY, i) for i in range(0, 60)]
    ok = escolhe_mantidos(criados)
    diarios = {i for i in range(7)}
    assert diarios <= ok
    # alem dos 7 diarios, no maximo 4 semanais
    assert len(ok) <= 7 + 4
    assert len(ok) >= 7 + 3
    assert 0 in ok and 59 not in ok


def test_varios_no_mesmo_dia_fica_o_mais_novo_do_dia():
    criados = [(NOW - 3600 * k, k) for k in range(5)]  # mesmo dia UTC
    assert escolhe_mantidos(criados) == {0}


def test_rotacao_apaga_so_backups_do_app_e_mantem_estranhos(tmp_path, monkeypatch):
    for i in range(0, 40):
        _mk(tmp_path, NOW - i * DAY, monkeypatch)
    pasta = tmp_path / 'backups'
    estranhos = ['fotos-familia.zip', 'backup-123.enc.bak', 'backup-abc.enc',
                 'meu-backup-1.enc', 'relatorio.manifest.json',
                 'backup-999.manifest.json', 'notas.txt']
    for nome in estranhos:
        (pasta / nome).write_text('nao mexer')
    (pasta / 'sub').mkdir()
    (pasta / 'sub' / 'backup-5.enc').write_text('nao mexer')
    res = rotaciona_backups(pasta, now=NOW)
    restantes = _encs(pasta)
    assert NOW in restantes
    assert len(restantes) <= 11
    assert len(restantes) >= 10
    for nome in estranhos:
        assert (pasta / nome).read_text() == 'nao mexer', nome
    assert (pasta / 'sub' / 'backup-5.enc').read_text() == 'nao mexer'
    # cada .enc mantido tem o manifesto; apagados levaram o manifesto junto
    assert len(list(pasta.glob('backup-*.manifest.json'))) == len(restantes) + 1
    assert res['verified_newest'] is True and res['pruned'] is True


def test_nao_apaga_o_unico_backup_valido_se_o_novo_nao_verifica(tmp_path, monkeypatch):
    for i in (3, 2, 1):
        _mk(tmp_path, NOW - i * DAY * 10, monkeypatch)
    pasta = tmp_path / 'backups'
    antes = _encs(pasta)
    # um "novo backup" corrompido, mais recente por nome
    (pasta / ('backup-%d.enc' % NOW)).write_bytes(b'lixo' * 20)
    (pasta / ('backup-%d.manifest.json' % NOW)).write_text('{}')
    with pytest.raises(ValueError):
        rotaciona_backups(pasta, now=NOW)
    assert _encs(pasta) == sorted(antes + [NOW])


def test_um_unico_backup_nunca_e_apagado(tmp_path, monkeypatch):
    _mk(tmp_path, NOW - 400 * DAY, monkeypatch)
    pasta = tmp_path / 'backups'
    res = rotaciona_backups(pasta, now=NOW)
    assert len(_encs(pasta)) == 1 and not res['deleted']


def test_senha_errada_nao_apaga_nada(tmp_path, monkeypatch):
    for i in range(0, 12):
        _mk(tmp_path, NOW - i * DAY, monkeypatch)
    pasta = tmp_path / 'backups'
    antes = _encs(pasta)
    monkeypatch.setenv('OMNI_BACKUP_PASS', 'outra-senha-diferente')
    with pytest.raises(ValueError):
        rotaciona_backups(pasta, now=NOW)
    assert _encs(pasta) == antes
