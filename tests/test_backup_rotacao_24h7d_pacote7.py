import datetime as dt

from engine.ops.backup import create_backup
from engine.ops.backup_rotacao_24h7d import (escolhe_24h_7d, ligada,
                                             rotaciona_24h_7d)

PASS = 'senha-de-teste-longa'
H = 3600
NOW = int(dt.datetime(2026, 11, 26, 12, 30, tzinfo=dt.timezone.utc).timestamp())


def _mk(root, epoch, monkeypatch):
    monkeypatch.setenv('OMNI_BACKUP_PASS', PASS)
    src = root / ('d-%d.json' % epoch)
    src.write_text('{}')
    out = root / 'backups'
    out.mkdir(exist_ok=True)
    return create_backup([src], root, out, now=epoch, destination='local')


def _encs(folder):
    return sorted(int(p.name[7:-4]) for p in folder.glob('backup-*.enc')
                  if p.name[7:-4].isdigit())


def test_escolha_pura_24_mais_recentes_e_7_dias():
    criados = [(NOW - i * H, i) for i in range(24 * 12)]  # 12 dias de hora em hora
    ok = escolhe_24h_7d(criados)
    assert set(range(24)) <= ok
    assert 0 in ok and 24 * 12 - 1 not in ok
    # 24 horarias + no maximo 7 diarias a mais
    assert 24 <= len(ok) <= 24 + 7


def test_rotacao_real_respeita_contagens_e_nao_toca_fora(tmp_path, monkeypatch):
    for i in range(14):
        _mk(tmp_path, NOW - i * H, monkeypatch)
    pasta = tmp_path / 'backups'
    (pasta / 'notas.txt').write_text('nao mexer')
    fora = tmp_path / 'outra'
    fora.mkdir()
    (fora / 'backup-5.enc').write_text('nao mexer')
    rotaciona_24h_7d(pasta, now=NOW, keep_hourly=4, keep_daily=2)
    resto = _encs(pasta)
    assert NOW in resto
    assert set(NOW - i * H for i in range(4)) <= set(resto)
    assert 4 <= len(resto) <= 4 + 2
    assert NOW - 12 * H not in resto
    assert (pasta / 'notas.txt').read_text() == 'nao mexer'
    assert (fora / 'backup-5.enc').read_text() == 'nao mexer'


def test_relatorio_nao_apaga_e_unico_valido_fica(tmp_path, monkeypatch):
    for i in range(6):
        _mk(tmp_path, NOW - i * H, monkeypatch)
    pasta = tmp_path / 'backups'
    antes = _encs(pasta)
    res = rotaciona_24h_7d(pasta, now=NOW, apenas_relatorio=True,
                           keep_hourly=2, keep_daily=1)
    assert _encs(pasta) == antes and res['apagaria']
    # um unico backup: nunca apaga
    solo = tmp_path / 'solo'
    solo.mkdir()
    _mk(solo, NOW, monkeypatch)
    rotaciona_24h_7d(solo / 'backups', now=NOW)
    assert _encs(solo / 'backups') == [NOW]


def test_flag_off_por_padrao():
    assert ligada({}) is False and ligada({'ODT_ROTACAO_24H_7D': '1'}) is True


def _rbd():
    import importlib.util
    import pathlib
    raiz = pathlib.Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location(
        'rbd_rot7', raiz / 'scripts' / 'run_backup_daily.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _roda(tmp_path, monkeypatch, flag, suspenso=False):
    m = _rbd()
    chamadas = []
    monkeypatch.setattr(m, '_rotacao_24h7d',
                        lambda pasta, now: chamadas.append(str(pasta)))
    monkeypatch.setattr(m, 'run_backup', lambda *a, **k: None)
    if suspenso:
        monkeypatch.setattr(m.backup_espaco, 'avalia',
                            lambda *a, **k: dict(estado='suspenso',
                                                 motivo='teto_de_backups',
                                                 usado_mb=1, teto_mb=1,
                                                 livre_mb=1))
    if flag:
        monkeypatch.setenv('ODT_ROTACAO_24H_7D', '1')
    else:
        monkeypatch.delenv('ODT_ROTACAO_24H_7D', raising=False)
    monkeypatch.setenv('OMNI_BACKUP_PASS', PASS)
    (tmp_path / 'r').mkdir()
    (tmp_path / 'd').mkdir()
    m.main(str(tmp_path / 'r'), str(tmp_path / 'd'), [], once=True,
           horario=True)
    return chamadas


def test_flag_off_nao_chama_rotacao_nova(tmp_path, monkeypatch):
    assert _roda(tmp_path, monkeypatch, False) == []


def test_flag_on_roda_so_na_pasta_do_omni_e_com_teto_cheio(tmp_path, monkeypatch):
    c = _roda(tmp_path, monkeypatch, True)
    assert c and all(x.replace('\\', '/').endswith('/r/backups') for x in c)
    (tmp_path / 'x').mkdir()
    c2 = _roda(tmp_path / 'x', monkeypatch, True, suspenso=True)
    assert len(c2) == 1 and c2[0].endswith('backups')
