"""Pacote 6: com as flags OFF, o runner nao importa, nao cria pasta, nao
grava em disco, nao abre thread nem rede (revisao do diff e2843b59..integ)."""
import json
import subprocess
import sys
from pathlib import Path


def _env_min(tmp_path):
    """Env minimo portavel: POSIX (PATH+HOME) ou Windows (SystemRoot, PATH, perfil temp)."""
    import os
    if os.name == 'nt':
        env = {k: os.environ[k] for k in ('SystemRoot', 'SYSTEMROOT', 'PATH', 'PATHEXT', 'COMSPEC') if k in os.environ}
        env.update(USERPROFILE=str(tmp_path), TEMP=str(tmp_path), TMP=str(tmp_path), HOME=str(tmp_path))
        return env
    return {'PATH': '/usr/bin:/bin', 'HOME': str(tmp_path)}

ROOT = Path(__file__).resolve().parents[1]

PROG = r'''
import json, os, sys, threading
sys.path.insert(0, %(root)r)
os.chdir(%(cwd)r)
ev = []
def hook(name, args):
    if name == 'open':
        path, mode, flags = args
        m = str(mode or '')
        w = any(c in m for c in 'wax+') or (
            isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT))
        if w and '__pycache__' not in str(path):
            ev.append(('open_write', str(path)))
    elif name in ('os.mkdir', 'os.rename', 'os.remove', 'os.rmdir',
                  'socket.connect', 'socket.getaddrinfo', 'subprocess.Popen',
                  'sqlite3.connect'):
        ev.append((name, str(args)[:60]))
import scripts.aceite_1_live_demo as A
import scripts.launcher_demo_continuo as Lc
before = set(sys.modules)
sys.addaudithook(hook)
for v in (None, '0', '', 'true', 'yes', ' 1'):
    if v is None:
        os.environ.pop('ODT_SELETOR_SOMBRA', None)
    else:
        os.environ['ODT_SELETOR_SOMBRA'] = v
    assert A._liga_seletor_sombra(None, None, None, [], []) is None
novos = sorted(m for m in set(sys.modules) - before
               if m.startswith(('engine.agents.seletor', 'engine.ops.coleta_universo',
                                'scripts.coletor_universo', 'scripts.relatorio',
                                'engine.data.selection_', 'engine.data.history_repo')))
ev = [e for e in ev if e[0] != 'os.putenv']
print(json.dumps({'novos': novos, 'eventos': ev,
                  'threads': threading.active_count()}))
'''


def _roda(tmp_path, extra_env):
    env = _env_min(tmp_path)
    env.update(extra_env)
    r = subprocess.run(
        [sys.executable, '-B', '-c', PROG % {'root': str(ROOT),
                                              'cwd': str(tmp_path)}],
        capture_output=True, text=True, env=env, cwd=str(tmp_path))
    assert r.returncode == 0, (r.stderr or '')[-400:]
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_flag_off_nao_importa_nada_nem_escreve_mesmo_com_caminhos_setados(
        tmp_path):
    alvo = tmp_path / 'sub' / 'selector_shadow.sqlite'
    res = _roda(tmp_path, {
        'ODT_SELETOR_HISTORICO_DB': str(tmp_path / 'h.sqlite'),
        'ODT_SELETOR_RECIBOS_DB': str(alvo),
        'ODT_SELETOR_SOMBRA_SIMBOLOS': 'frxEURUSD'})
    assert res['novos'] == []                 # nenhum modulo novo importado
    assert res['eventos'] == []               # sem mkdir/escrita/rede/processo
    assert res['threads'] == 1
    assert sorted(x.name for x in tmp_path.iterdir()) == []


def test_literal_da_flag_no_runner_e_igual_ao_do_modulo():
    from engine.agents import seletor_sombra as ss
    src = (ROOT / 'scripts' / 'aceite_1_live_demo.py').read_text(
        encoding='utf-8')
    assert "os.environ.get('%s') != '1'" % ss.FLAG in src


def test_coletor_off_nao_cria_pasta_nem_banco(tmp_path):
    root = tmp_path / 'colroot'
    r = subprocess.run(
        [sys.executable, '-B', '-m', 'engine.ops.coleta_universo',
         '--root', str(root)],
        capture_output=True, text=True, cwd=str(ROOT),
        env=_env_min(tmp_path))
    assert r.returncode == 2 and 'COLETA_UNIVERSO_OFF' in r.stdout
    assert not root.exists()


def test_launcher_do_coletor_recusa_fora_do_windows_isolado_sem_criar_nada(
        tmp_path):
    root = tmp_path / 'colroot2'
    r = subprocess.run(
        [sys.executable, '-B', str(ROOT / 'scripts' /
                                   'coletor_universo_launch.py'),
         '--root', str(root)],
        capture_output=True, text=True, cwd=str(tmp_path),
        env=_env_min(tmp_path))
    assert r.returncode != 0 and 'WINDOWS_ISOLATED_REQUIRED' in r.stderr
    assert not root.exists()


def test_relatorio_e_boot_nao_sao_importados_pelo_runner():
    for rel in ('scripts/aceite_1_live_demo.py',
                'scripts/launcher_demo_continuo.py'):
        src = (ROOT / rel).read_text(encoding='utf-8')
        assert 'relatorio_pos_dry' not in src
        assert 'coleta_universo' not in src
