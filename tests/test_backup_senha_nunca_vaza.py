"""Senha do backup: sentinela nunca aparece em stdout/stderr/traceback/status;
sem senha (ou < 12 chars) falha fechado e nao grava nada sem cifra."""
import json
import os
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
SENT = 'SENTINELA-ABCDEF-987654'


def _env(pw):
    e = {k: v for k, v in os.environ.items() if k != 'OMNI_BACKUP_PASS'}
    if pw is not None:
        e['OMNI_BACKUP_PASS'] = pw
    e['PYTHONPATH'] = str(RAIZ)
    return e


def _root(tmp_path):
    (tmp_path / 'd').mkdir()
    (tmp_path / 'd' / 'a.json').write_text('{"k": 1}')
    return tmp_path


def _roda(args, pw):
    return subprocess.run([sys.executable] + args, capture_output=True,
                          text=True, timeout=120, env=_env(pw), cwd=str(RAIZ))


def _arquivos(root):
    return sorted(p.relative_to(root).as_posix() for p in root.rglob('*')
                  if p.is_file() and 'a.json' not in p.name)


def test_script_restauracao_com_sentinela_nao_vaza(tmp_path):
    r = _root(tmp_path)
    p = _roda(['scripts/backup_teste_restauracao.py', '--root', str(r),
               '--sources', 'd/a.json'], SENT)
    assert p.returncode == 0, p.stderr[-300:]
    assert SENT not in p.stdout and SENT not in p.stderr
    assert json.loads(p.stdout)['ok'] is True


def test_script_restauracao_sem_senha_falha_fechado(tmp_path):
    r = _root(tmp_path)
    for pw in (None, 'curta-11ch'):
        p = _roda(['scripts/backup_teste_restauracao.py', '--root', str(r),
                   '--sources', 'd/a.json'], pw)
        assert p.returncode != 0
        assert 'OMNI_BACKUP_PASS' in p.stderr           # erro claro
        if pw:
            assert pw not in p.stderr and pw not in p.stdout
        assert not list((r / 'backups').glob('*')) if (r / 'backups').exists() else True
    assert _arquivos(r) == []


def test_run_backup_daily_sem_senha_nao_grava_backup_sem_cifra(tmp_path):
    r = _root(tmp_path)
    drive = tmp_path / 'drive'
    drive.mkdir()
    for pw in (None, 'curta-11ch'):
        p = _roda(['scripts/run_backup_daily.py', '--root', str(r),
                   '--drive-dir', str(drive), '--sources', 'd/a.json',
                   '--once'], pw)
        assert p.returncode != 0
        assert 'OMNI_BACKUP_PASS' in (p.stderr + p.stdout)
        assert not list(drive.iterdir())
        assert not [f for f in (r / 'backups').glob('*') if f.suffix in ('.enc', '.json')] \
            if (r / 'backups').exists() else True


def test_run_backup_daily_com_sentinela_nao_vaza_no_output(tmp_path):
    r = _root(tmp_path)
    drive = tmp_path / 'drive'
    drive.mkdir()
    p = _roda(['scripts/run_backup_daily.py', '--root', str(r),
               '--drive-dir', str(drive), '--sources', 'd/a.json', '--once'], SENT)
    assert p.returncode == 0, p.stderr[-400:]
    assert SENT not in p.stdout and SENT not in p.stderr
    for f in list((r / 'backups').rglob('*')) + list(drive.rglob('*')):
        if f.is_file():
            assert SENT.encode() not in f.read_bytes()
    assert any(f.suffix == '.enc' for f in drive.iterdir())
