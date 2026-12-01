"""wip21 (pacote 4): --local-only (nunca chama a API do Drive) e falha de upload no modo
drive_api visivel no /saude (ATENCAO com a classe do erro + fallback), sem silencio."""
import json
import time

import pytest

import scripts.run_backup as rb
import scripts.run_backup_daily as rbd
from engine.data import saude_fontes as sf
from engine.ops import backup_drive
from engine.ops.backup import verify_restore
from engine.ops.backup_retention import prune_old_backups


@pytest.fixture
def amb(tmp_path, monkeypatch):
    monkeypatch.setenv('OMNI_BACKUP_PASS', 'senha-de-teste-nao-real')
    root = tmp_path / 'root'
    root.mkdir()
    (root / 'dados.json').write_text('{"a": 1}', encoding='utf-8')
    drive = tmp_path / 'drive'
    drive.mkdir()
    work = tmp_path / 'work'
    work.mkdir()
    sf._MARCAS.clear()
    yield root, drive, work
    sf._MARCAS.clear()


def _manifesto_externo(pasta):
    ms = sorted(pasta.glob('backup-*.manifest.json'))
    assert len(ms) == 1
    return json.loads(ms[0].read_text(encoding='utf-8'))


def _nao_chamar(*a, **k):
    raise AssertionError('upload_para_drive chamado em modo local-only')


def test_local_only_run_backup_nao_chama_api_e_restaura(amb, tmp_path, monkeypatch):
    root, drive, _work = amb
    monkeypatch.setattr(backup_drive, 'upload_para_drive', _nao_chamar)
    man = rb.main(str(root), str(drive), ['dados.json'], local_only=True)
    assert man['destination'] == 'local' and man['sent'] is False
    assert _manifesto_externo(root / 'backups')['destination'] == 'local'
    assert _manifesto_externo(drive)['destination'] == 'local'
    enc = sorted((root / 'backups').glob('backup-*.enc'))[0]
    enc_drive = sorted(drive.glob('backup-*.enc'))[0]
    out = root / 'restaurado'
    out.mkdir()
    verify_restore(enc, root, out)
    assert (out / 'dados.json').read_text(encoding='utf-8') == '{"a": 1}'
    rel = prune_old_backups(drive, now=int(time.time()), apenas_relatorio=True)
    assert rel['deleted'] == [] and enc_drive.exists()   # relatorio nao apaga


def test_local_only_no_daily_registra_ok_sem_fallback(amb, monkeypatch):
    root, drive, work = amb
    monkeypatch.setattr(backup_drive, 'upload_para_drive', _nao_chamar)
    rbd.main(str(root), str(drive), ['dados.json'], once=True, work_root=str(work),
             local_only=True)
    b = sf.painel_saude(work, agora=time.time(), mercado_aberto=True)['fontes']['backup']
    assert b['estado'] == 'OK'
    assert 'backup_upload' not in sf.fallbacks(work)


@pytest.mark.parametrize('retorno,classe', [
    ({'sent': False, 'drive': 'oauth_pendente', 'detail': 'token OAuth ausente SEGREDO-x'},
     'oauth_pendente'),
    ({'sent': False, 'drive': 'erro', 'detail': 'ConnectionError: SEGREDO-y'},
     'ConnectionError'),
])
def test_drive_api_falha_de_upload_vira_atencao_e_fallback(amb, monkeypatch, retorno, classe):
    root, drive, work = amb
    monkeypatch.setattr(backup_drive, 'upload_para_drive', lambda *a, **k: dict(retorno))
    rbd.main(str(root), str(drive), ['dados.json'], once=True, work_root=str(work))
    assert list(drive.glob('backup-*.enc'))                 # o backup local continua valendo
    b = sf.painel_saude(work, agora=time.time(), mercado_aberto=True)['fontes']['backup']
    assert b['estado'] == 'ATENCAO' and b['erro'] == 'upload_drive:' + classe
    fb = sf.fallbacks(work)['backup_upload']
    assert fb['classe'] == classe and fb['n'] == 1
    blob = (work / 'saude-fontes' / 'saude_fontes.json').read_text() if (
        work / 'saude-fontes' / 'saude_fontes.json').exists() else json.dumps(
        sf._le(work))
    assert 'SEGREDO' not in blob and 'SEGREDO' not in json.dumps(b)


def test_drive_api_sent_true_fica_ok_sem_fallback(amb, monkeypatch):
    root, drive, work = amb
    monkeypatch.setattr(backup_drive, 'upload_para_drive',
                        lambda *a, **k: {'sent': True, 'drive': 'ok', 'drive_file_id': 'x'})
    rbd.main(str(root), str(drive), ['dados.json'], once=True, work_root=str(work))
    b = sf.painel_saude(work, agora=time.time(), mercado_aberto=True)['fontes']['backup']
    assert b['estado'] == 'OK' and 'backup_upload' not in sf.fallbacks(work)


def test_flag_local_only_esta_nas_duas_clis():
    for nome in ('run_backup.py', 'run_backup_daily.py'):
        txt = (rb.Path(rb.__file__).parent / nome).read_text(encoding='utf-8')
        assert "add_argument('--local-only'" in txt


def test_cli_daily_local_only_ok_sem_segredo_e_sem_flag_atencao(tmp_path):
    """Substitui o teste antigo (deselect declarado): por subprocess, com e sem a flag."""
    import os
    import subprocess
    import sys
    from pathlib import Path
    raiz = Path(__file__).resolve().parents[1]
    sent = 'SENTINELA-ABCDEF-987654'
    estados = {}
    for flag in (['--local-only'], []):
        base = tmp_path / ('c' + str(len(flag)))
        r = base / 'root'
        (r / 'd').mkdir(parents=True)
        (r / 'd' / 'a.json').write_text('{"k": 1}')
        drive = base / 'drive'
        drive.mkdir()
        work = base / 'work'
        work.mkdir()
        e = dict(os.environ, OMNI_BACKUP_PASS=sent, PYTHONPATH=str(raiz))
        p = subprocess.run(
            [sys.executable, 'scripts/run_backup_daily.py', '--root', str(r),
             '--drive-dir', str(drive), '--sources', 'd/a.json',
             '--work-root', str(work), '--once'] + flag,
            capture_output=True, text=True, timeout=120, env=e, cwd=str(raiz))
        assert p.returncode == 0, p.stderr[-400:]
        res = sf.avalia(work, ('backup', 'backup_restauracao'))
        estados[len(flag)] = res['backup']['estado']
        assert res['backup_restauracao']['estado'] == 'OK'
        for f in work.rglob('*'):
            if f.is_file():
                assert sent.encode() not in f.read_bytes()
        st = json.loads((work / 'backup-status.json').read_text())
        assert st['estado'] == 'ok' and sent not in json.dumps(st)
    assert estados[1] == 'OK' and estados[0] == 'ATENCAO'
