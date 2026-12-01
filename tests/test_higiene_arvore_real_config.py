"""Higiene (pacote 4): nenhum teste escreve config REAL / estado na arvore do repo."""
import importlib.util
import os
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _conf():
    spec = importlib.util.spec_from_file_location('conftest_raiz_h', REPO / 'conftest.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_env_aponta_para_tmp_em_todo_teste():
    for nome in ('OMNI_REAL_CONFIG_ROOT', 'ODT_WORK_ROOT'):
        p = Path(os.environ[nome]).resolve()
        assert REPO not in p.parents and p != REPO, nome


def test_desativar_sem_root_nao_toca_a_arvore():
    from engine.ops import real_config
    antes = (REPO / 'config' / 'real.json').exists()
    real_config.desativar()
    assert (REPO / 'config' / 'real.json').exists() == antes
    assert not str(real_config._path().resolve()).startswith(str(REPO))


def test_caminho_padrao_producao_vem_da_env_no_stop_server():
    src = (REPO / 'engine' / 'application' / 'forex_demo_stop_server.py').read_text(encoding='utf-8')
    assert "_os.environ['OMNI_REAL_CONFIG_ROOT'] = str(root)" in src


def test_guarda_lista_detecta_arquivo_novo(tmp_path):
    c = _conf()
    (tmp_path / 'a.txt').write_text('x')
    antes = c._lista_arvore(str(tmp_path))
    (tmp_path / 'config').mkdir()
    (tmp_path / 'config' / 'real.json').write_text('{}')
    (tmp_path / 'x.pyc').write_text('')
    (tmp_path / 'node_modules').mkdir()
    (tmp_path / 'node_modules' / 'q.js').write_text('')
    novos = c._lista_arvore(str(tmp_path)) - antes
    assert novos == {os.path.join('config', 'real.json')}
