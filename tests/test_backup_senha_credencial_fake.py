"""Backup: a senha vem do Credential Manager ANTES da env. O teste antigo
(test_backup_senha_nunca_vaza) assume cofre vazio e falha numa PC que ja tem
a credencial real. Aqui o backend nativo e trocado por um fake DENTRO do
subprocesso (sem tocar o produto): cofre vazio + sem env = falha fechada e
nada gravado; cofre com senha valida = backup cifrado e sentinela fora do log."""
import os
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
SENT = 'CRED-FAKE-SENTINELA-123456'

PROG = r'''
import runpy, sys, types
fake = types.ModuleType('engine.application.windows_credential')
VALOR = %(valor)r
fake.ler_credencial = lambda alvo: VALOR
import engine.application as _pkg
sys.modules['engine.application.windows_credential'] = fake
_pkg.windows_credential = fake
sys.argv = ['scripts/run_backup_daily.py'] + %(args)r
runpy.run_path('scripts/run_backup_daily.py', run_name='__main__')
'''


def _env(tmp_path):
    e = {k: v for k, v in os.environ.items() if k != 'OMNI_BACKUP_PASS'}
    e['PYTHONPATH'] = str(RAIZ)
    return e


def _roda(tmp_path, valor):
    (tmp_path / 'd').mkdir()
    (tmp_path / 'd' / 'a.json').write_text('{"k": 1}')
    drive = tmp_path / 'drive'
    drive.mkdir()
    args = ['--root', str(tmp_path), '--drive-dir', str(drive),
            '--sources', 'd/a.json', '--once']
    p = subprocess.run([sys.executable, '-B', '-c', PROG % {'valor': valor, 'args': args}],
                       capture_output=True, text=True, timeout=120,
                       env=_env(tmp_path), cwd=str(RAIZ))
    return p, drive


def test_cofre_vazio_e_sem_env_falha_fechado_e_nao_grava(tmp_path):
    p, drive = _roda(tmp_path, None)
    assert p.returncode != 0
    assert 'OMNI_BACKUP_PASS' in ((p.stderr or '') + (p.stdout or ''))
    assert not list(drive.iterdir())


def test_cofre_com_senha_curta_falha_fechado(tmp_path):
    p, drive = _roda(tmp_path, 'curta-11ch')
    assert p.returncode != 0
    assert not list(drive.iterdir())


def test_cofre_com_senha_valida_cifra_e_nao_vaza(tmp_path):
    p, drive = _roda(tmp_path, SENT)
    assert p.returncode == 0, (p.stderr or '')[-400:]
    assert SENT not in (p.stdout or '') and SENT not in (p.stderr or '')
    assert any(f.suffix == '.enc' for f in drive.iterdir())
    for f in list(tmp_path.rglob('*')):
        if f.is_file():
            assert SENT.encode() not in f.read_bytes()
