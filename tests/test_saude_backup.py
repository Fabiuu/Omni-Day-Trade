"""Fonte 'backup' e 'backup_restauracao' no painel de saude (limite 26 h)."""
import json
import os
import subprocess
import sys
from pathlib import Path

import engine.data.saude_fontes as SF

RAIZ = Path(__file__).resolve().parents[1]
T0 = 1_800_000_000.0
SENT = 'SENTINELA-ABCDEF-987654'


def test_limites_e_painel():
    assert SF.LIMIAR_S['backup'] == 26 * 3600.0
    assert SF.LIMIAR_S['backup_restauracao'] == 26 * 3600.0
    assert 'backup' in SF.FONTES_PAINEL and 'backup_restauracao' in SF.FONTES_PAINEL


def test_ok_atrasado_e_erro(tmp_path):
    SF.registra(tmp_path, 'backup', True, agora=T0)
    assert SF.avalia(tmp_path, ('backup',), agora=T0 + 25 * 3600)['backup']['estado'] == 'OK'
    assert SF.avalia(tmp_path, ('backup',), agora=T0 + 27 * 3600)['backup']['estado'] == 'FALHA'
    SF.registra(tmp_path, 'backup_restauracao', True, agora=T0)
    SF.registra(tmp_path, 'backup_restauracao', False, 'ValueError', agora=T0 + 60)
    r = SF.avalia(tmp_path, ('backup_restauracao',), agora=T0 + 120)
    assert r['backup_restauracao']['estado'] == 'FALHA'     # imediata
    assert r['backup_restauracao']['erro'] == 'ValueError'


def test_nunca_registrou_restauracao_e_falha_se_ja_errou(tmp_path):
    SF.registra(tmp_path, 'backup_restauracao', False, 'ValueError', agora=T0)
    assert SF.avalia(tmp_path, ('backup_restauracao',), agora=T0 + 5)['backup_restauracao']['estado'] == 'FALHA'


def _daily(tmp_path, pw, work):
    r = tmp_path / 'root'
    (r / 'd').mkdir(parents=True)
    (r / 'd' / 'a.json').write_text('{"k": 1}')
    drive = tmp_path / 'drive'
    drive.mkdir()
    e = {k: v for k, v in os.environ.items() if k != 'OMNI_BACKUP_PASS'}
    if pw:
        e['OMNI_BACKUP_PASS'] = pw
    e['PYTHONPATH'] = str(RAIZ)
    return subprocess.run(
        [sys.executable, 'scripts/run_backup_daily.py', '--root', str(r),
         '--drive-dir', str(drive), '--sources', 'd/a.json',
         '--work-root', str(work), '--once'],
        capture_output=True, text=True, timeout=120, env=e, cwd=str(RAIZ))


def test_run_backup_daily_registra_saude_e_status_sem_segredo(tmp_path):
    work = tmp_path / 'work'
    work.mkdir()
    p = _daily(tmp_path, SENT, work)
    assert p.returncode == 0, p.stderr[-400:]
    r = SF.avalia(work, ('backup', 'backup_restauracao'))
    # backup local OK; sem token OAuth no ambiente de teste o envio ao
    # Drive fica pendente: a fonte mostra ATENCAO com a CLASSE do erro
    # (desenho aprovado - o backup local nao e afetado)
    assert r['backup']['estado'] == 'ATENCAO'
    assert r['backup']['erro'] == 'upload_drive:oauth_pendente'
    assert r['backup_restauracao']['estado'] == 'OK'
    for f in work.rglob('*'):
        if f.is_file():
            assert SENT.encode() not in f.read_bytes()
    st = json.loads((work / 'backup-status.json').read_text())
    assert st['estado'] == 'ok' and SENT not in json.dumps(st)


def test_run_backup_daily_sem_senha_registra_falha_sem_segredo(tmp_path):
    work = tmp_path / 'work'
    work.mkdir()
    p = _daily(tmp_path, None, work)
    assert p.returncode != 0
    r = SF.avalia(work, ('backup',))
    assert r['backup']['estado'] == 'FALHA' and r['backup']['erro'] in (None, 'ValueError')
    st = json.loads((work / 'backup-status.json').read_text())
    assert st['estado'] == 'falhou' and 'OMNI_BACKUP_PASS' not in json.dumps(st)


def test_backup_atencao_acima_de_25h_e_falha_a_partir_de_26h(tmp_path):
    SF.registra(tmp_path, 'backup', True, agora=T0)
    est = lambda h: SF.avalia(tmp_path, ('backup',), agora=T0 + h * 3600 + 1)['backup']
    assert est(24)['estado'] == 'OK'
    assert est(25)['estado'] == 'ATENCAO' and est(25)['erro'] == 'atrasado'
    assert est(25.9)['estado'] == 'ATENCAO'
    assert est(26.1)['estado'] == 'FALHA'


def test_outras_fontes_nao_ganham_atencao_por_idade(tmp_path):
    SF.registra(tmp_path, 'news', True, agora=T0)
    assert SF.avalia(tmp_path, ('news',), agora=T0 + 10700)['news']['estado'] == 'OK'
    assert SF.ATENCAO_S == {'backup': 25 * 3600.0}


def test_destino_dentro_do_work_root_e_recusado(tmp_path):
    work = tmp_path / 'work'
    (work / 'dentro').mkdir(parents=True)
    r = tmp_path / 'root'
    (r / 'd').mkdir(parents=True)
    (r / 'd' / 'a.json').write_text('{}')
    e = {k: v for k, v in os.environ.items()}
    e['OMNI_BACKUP_PASS'] = 'senha-de-teste-longa-123'
    e['PYTHONPATH'] = str(RAIZ)
    p = subprocess.run(
        [sys.executable, 'scripts/run_backup_daily.py', '--root', str(r),
         '--drive-dir', str(work / 'dentro'), '--sources', 'd/a.json',
         '--work-root', str(work), '--once'],
        capture_output=True, text=True, timeout=120, env=e, cwd=str(RAIZ))
    assert p.returncode != 0 and 'work_root' in p.stderr
    assert not list((work / 'dentro').iterdir())


def test_falha_imediata_so_para_backup_restauracao_demais_fontes_iguais(tmp_path):
    assert SF.FALHA_IMEDIATA == frozenset(('backup_restauracao',))
    for f in ('backup', 'news', 'cot', 'feed', 'gdelt_doc'):
        SF.registra(tmp_path, f, True, agora=T0)
        SF.registra(tmp_path, f, False, 'Erro', agora=T0 + 60)
        r = SF.avalia(tmp_path, (f,), agora=T0 + 120)[f]
        assert r['estado'] == 'ATENCAO', f   # erro novo continua ATENCAO
    SF.registra(tmp_path, 'backup_restauracao', True, agora=T0)
    assert SF.avalia(tmp_path, ('backup_restauracao',), agora=T0 + 5)['backup_restauracao']['estado'] == 'OK'
