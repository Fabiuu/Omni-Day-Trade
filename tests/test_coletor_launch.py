"""Launcher do coletor: pins por hash, root obrigatorio, janela Windows isolada."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

_p = Path(__file__).resolve().parent.parent / 'scripts' / 'coletor_launch.py'
_s = importlib.util.spec_from_file_location('coletor_launch', _p)
L = importlib.util.module_from_spec(_s)
_s.loader.exec_module(L)


def test_pins_do_repo_batem_com_os_arquivos():
    assert L.valida_pins() == L.calcula_pins()
    pins = json.loads(L.PINS.read_text(encoding='utf-8'))
    assert 'coleta_publica_deriv.py' in pins and 'schemas/ticks_request.schema.json' in pins


def test_pin_divergente_e_recusado(tmp_path):
    errado = dict(L.calcula_pins(), **{'coleta_publica_deriv.py': '0' * 64})
    f = tmp_path / 'pins.json'
    f.write_text(json.dumps(errado), encoding='utf-8')
    with pytest.raises(RuntimeError, match='COLETA_PIN_MISMATCH'):
        L.valida_pins(f)


def test_sem_root_falha_fechado():
    with pytest.raises(RuntimeError, match='COLETA_ROOT_REQUIRED'):
        L.main([])


def test_fora_do_windows_isolado_recusa(tmp_path):
    with pytest.raises(RuntimeError, match='WINDOWS_ISOLATED_REQUIRED'):
        L.main(['--root', str(tmp_path)])
