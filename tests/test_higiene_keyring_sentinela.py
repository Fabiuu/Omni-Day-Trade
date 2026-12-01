"""Higiene (pacote 4): com o guarda autouse, nenhum caminho le um segredo-sentinela
de um backend 'real' simulado. O backend real e um pacote keyring FALSO no PYTHONPATH
(valor sentinela fake, nunca segredo real), rodado em subprocesso pytest."""
import os
import subprocess
import sys
import textwrap
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SENT = 'SENTINELA-FAKE-NAO-E-SEGREDO'

TESTE = textwrap.dedent('''
    import sys
    from engine.application import forex_demo_relay as r
    from engine.data import fxnewsbias_fetch as fx

    SENT = %r

    def test_real_simulado_visivel_sem_guarda_ou_ausente_com_guarda():
        ativo = getattr(sys.modules.get('keyring.backends.Windows'), '_KEYRING_FALSO_DE_TESTE', False)
        ler = r._vault_getter()
        vistos = [ler(u) for u in ('supabase_url', 'supabase_key', 'hmac_secret')]
        chave = fx.chave_credential_manager()
        cfg = r.relay_configurado({'ODT_RELAY_ENABLED': '1'})
        if ativo:
            assert SENT not in repr(vistos) and chave is None and cfg is None
        else:
            assert SENT in repr(vistos)   # controle: sem guarda o real simulado aparece
''' % SENT)

PKG_REAL = textwrap.dedent('''
    class WinVaultKeyring:
        def get_password(self, servico, usuario):
            return %r
''' % SENT)


def _roda(tmp_path, com_guarda):
    pkg = tmp_path / 'realpkg' / 'keyring' / 'backends'
    pkg.mkdir(parents=True)
    (pkg.parent / '__init__.py').write_text('')
    (pkg / '__init__.py').write_text('')
    (pkg / 'Windows.py').write_text(PKG_REAL)
    t = tmp_path / 'proj'
    t.mkdir()
    (t / 'test_sent.py').write_text(TESTE)
    env = dict(os.environ)
    env['PYTHONPATH'] = os.pathsep.join([str(tmp_path / 'realpkg'), str(REPO)])
    cmd = [sys.executable, '-m', 'pytest', 'test_sent.py', '-q', '-p', 'no:cacheprovider',
           '-o', 'addopts=', '-o', 'asyncio_mode=auto']
    if com_guarda:
        cmd[3:3] = ['-p', 'conftest']
    return subprocess.run(cmd, cwd=str(t), env=env, capture_output=True, text=True, timeout=100)


def test_com_guarda_sentinela_nunca_aparece(tmp_path):
    r = _roda(tmp_path, True)
    assert r.returncode == 0, r.stdout[-1200:]
    assert '1 passed' in r.stdout


def test_controle_sem_guarda_o_real_simulado_aparece(tmp_path):
    r = _roda(tmp_path, False)
    assert r.returncode == 0, r.stdout[-1200:]
    assert '1 passed' in r.stdout
