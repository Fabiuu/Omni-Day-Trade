"""empacota_runner chama o preflight de fontes (windows_manifest) fail-closed."""
import importlib.util
import os
import shutil
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location(
    'empacota_runner_fl', REPO / 'scripts' / 'empacota_runner.py')
emp = importlib.util.module_from_spec(spec)
sys.modules['empacota_runner_fl'] = emp
spec.loader.exec_module(emp)


@pytest.fixture(scope='module')
def base(tmp_path_factory):
    d = tmp_path_factory.mktemp('estagio_base')
    for pasta in ('engine', 'portable', 'scripts'):
        shutil.copytree(REPO / pasta, d / pasta,
                        ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    return d


def _copia(base, tmp_path):
    d = tmp_path / 'e'
    shutil.copytree(base, d)
    return d


def test_arvore_atual_passa_e_resume(base, tmp_path):
    e = _copia(base, tmp_path)
    r = emp.confere_fontes_leves(e)
    assert r['ok'] is True and r['n'] > 10 and 'websockets' in r['externas']


def test_dependencia_nova_reprova(base, tmp_path):
    e = _copia(base, tmp_path)
    ponto = REPO / 'portable' / 'windows_manifest.py'
    import importlib
    sys.path.insert(0, str(REPO))
    try:
        from portable import windows_manifest as m
    finally:
        sys.path.pop(0)
    alvo = e / m.ENTRYPOINTS[0]
    alvo.write_text(alvo.read_text(encoding='utf-8') + '\nimport pacote_nao_revisado\n',
                    encoding='utf-8')
    with pytest.raises(SystemExit, match='leves'):
        emp.confere_fontes_leves(e)


def test_symlink_na_fonte_reprova(base, tmp_path):
    e = _copia(base, tmp_path)
    from portable import windows_manifest as m
    alvo = e / m.ENTRYPOINTS[0]
    real = e / 'copia_real.py'
    real.write_bytes(alvo.read_bytes())
    alvo.unlink()
    try:
        os.symlink(real, alvo)
    except OSError:
        pytest.skip('sem privilegio de symlink de arquivo')
    with pytest.raises(SystemExit, match='REPROVOU'):
        emp.confere_fontes_leves(e)


def test_pins_do_coletor_conferem_no_estagio(base, tmp_path):
    e = _copia(base, tmp_path)
    # pins vem do estagio junto do arquivo pinado (engine/ops)
    assert (e / 'engine' / 'ops' / 'coleta_publica_pins.json').is_file()
    assert emp.confere_pins_coletor(e) >= 8


def test_pin_ou_arquivo_pinado_divergente_reprova_o_pacote(base, tmp_path):
    e = _copia(base, tmp_path)
    arq = e / 'engine' / 'ops' / 'coleta_publica_deriv.py'
    arq.write_bytes(arq.read_bytes() + b'\n# alterado sem regerar o pin\n')
    with pytest.raises(SystemExit, match='divergem'):
        emp.confere_pins_coletor(e)


def test_pin_alterado_com_arquivo_intacto_reprova(base, tmp_path):
    e = _copia(base, tmp_path)
    import json
    pj = e / 'engine' / 'ops' / 'coleta_publica_pins.json'
    d = json.loads(pj.read_text(encoding='utf-8'))
    d['coleta_publica_deriv.py'] = '0' * 64
    pj.write_text(json.dumps(d), encoding='utf-8')
    with pytest.raises(SystemExit, match='divergem'):
        emp.confere_pins_coletor(e)
