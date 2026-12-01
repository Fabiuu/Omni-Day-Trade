"""Launcher com pins do coletor do universo: valida, recusa e nao instala."""
import importlib.util
import json
import os
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
_s = importlib.util.spec_from_file_location(
    'coletor_universo_launch', REPO / 'scripts' / 'coletor_universo_launch.py')
cl = importlib.util.module_from_spec(_s)
_s.loader.exec_module(cl)


def test_pins_do_repo_conferem_com_os_arquivos():
    atual = cl.valida_pins()
    assert 'engine/ops/coleta_universo.py' in atual
    assert 'engine/ops/coleta_publica_deriv.py' in atual
    assert 'engine/data/forex_universe_20261112.py' in atual
    assert any(k.startswith('schemas/') for k in atual)


def test_pin_divergente_recusa(tmp_path):
    d = json.loads(cl.PINS.read_text(encoding='utf-8'))
    d['engine/ops/coleta_universo.py'] = '0' * 64
    p = tmp_path / 'pins.json'
    p.write_text(json.dumps(d), encoding='utf-8')
    with pytest.raises(RuntimeError, match='PIN_MISMATCH'):
        cl.valida_pins(p)


def test_arquivo_extra_ou_faltando_nos_pins_recusa(tmp_path):
    d = json.loads(cl.PINS.read_text(encoding='utf-8'))
    d.pop('engine/data/forex_universe_20261112.py')
    p = tmp_path / 'pins.json'
    p.write_text(json.dumps(d), encoding='utf-8')
    with pytest.raises(RuntimeError, match='PIN_MISMATCH'):
        cl.valida_pins(p)


def test_sem_root_ou_fora_do_windows_recusa(tmp_path):
    with pytest.raises(RuntimeError, match='ROOT_REQUIRED'):
        cl.main([])
    if os.name != 'nt':
        with pytest.raises(RuntimeError, match='WINDOWS_ISOLATED_REQUIRED'):
            cl.main(['--root', str(tmp_path)])


def test_launcher_nao_cria_nada_ao_importar_nem_liga_a_flag():
    assert os.environ.get('ODT_COLETA_UNIVERSO') != '1'
    src = (REPO / 'scripts' / 'coletor_universo_launch.py').read_text(encoding='utf-8')
    assert src.count("os.environ['ODT_COLETA_UNIVERSO'] = '1'") == 1
    assert "executa" in src and src.index("os.environ['ODT_COLETA_UNIVERSO']") > src.index('def executa')
