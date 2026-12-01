# v22x37n: NUMBA_CACHE_DIR estavel e gravavel antes do numba; respeita o
# valor ja definido; falha nao derruba; so o prewarm (universo 25) chama.
import re
from pathlib import Path

import scripts.aceite_1_live_demo as runner

ROOT = Path(__file__).resolve().parents[1]


def test_respeita_valor_ja_definido():
    env = {'NUMBA_CACHE_DIR': 'X:\\ja'}
    assert runner._fixa_numba_cache_dir(env) == 'X:\\ja'
    assert env['NUMBA_CACHE_DIR'] == 'X:\\ja'


def test_windows_usa_localappdata_estavel(tmp_path):
    env = {'LOCALAPPDATA': str(tmp_path)}
    r = runner._fixa_numba_cache_dir(env, plataforma='win32')
    assert r == str(tmp_path / 'OmniDayTrade' / 'numba_cache')
    assert env['NUMBA_CACHE_DIR'] == r and Path(r).is_dir()
    assert not (Path(r) / '.probe_write').exists()


def test_linux_usa_xdg(tmp_path):
    env = {'XDG_CACHE_HOME': str(tmp_path)}
    r = runner._fixa_numba_cache_dir(env, plataforma='linux')
    assert r == str(tmp_path / 'OmniDayTrade' / 'numba_cache')


def test_nao_gravavel_nao_derruba_e_nao_define(tmp_path):
    arq = tmp_path / 'arquivo'
    arq.write_text('x')
    env = {'LOCALAPPDATA': str(arq)}   # base e um arquivo: makedirs falha
    assert runner._fixa_numba_cache_dir(env, plataforma='win32') is None
    assert 'NUMBA_CACHE_DIR' not in env


def test_so_o_prewarm_do_universo25_chama():
    src = (ROOT / 'scripts' / 'aceite_1_live_demo.py').read_text(
        encoding='utf-8')
    assert src.count('_fixa_numba_cache_dir()') == 1
    assert re.search(r"_preaquece_task = asyncio\.ensure_future\(\n\s+"
                     r"_preaquece_imports\(", src)
