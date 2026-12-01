"""Ligacao do seletor sombra no runner: default OFF = nada acontece."""
import importlib.util
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
SRC = (RAIZ / 'scripts' / 'aceite_1_live_demo.py').read_text(encoding='utf-8')


def _mod():
    spec = importlib.util.spec_from_file_location(
        'aceite_1_live_demo_t', RAIZ / 'scripts' / 'aceite_1_live_demo.py')
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


class _KrQueNaoPodeSerUsado:
    def get_password(self, *a):
        raise AssertionError('Vault tocado com a flag OFF')


class _Args:
    llm_service = 'x'


def test_flag_off_devolve_none_sem_tocar_em_nada(monkeypatch):
    monkeypatch.delenv('ODT_SELETOR_SOMBRA', raising=False)
    m = _mod()
    assert m._liga_seletor_sombra(object(), _Args(),
                                  _KrQueNaoPodeSerUsado(), ['groq'],
                                  [['qwen/qwen3.8-27b']]) is None


def test_flag_on_sem_medidor_ou_sem_rota_fica_off(monkeypatch, capsys):
    monkeypatch.setenv('ODT_SELETOR_SOMBRA', '1')
    m = _mod()

    class Fc:
        medidor = None
    assert m._liga_seletor_sombra(Fc(), _Args(), _KrQueNaoPodeSerUsado(),
                                  ['groq'], [['qwen/qwen3.8-27b']]) is None
    assert 'SELETOR_SOMBRA_OFF' in capsys.readouterr().out

    class Fc2:
        medidor = object()
    assert m._liga_seletor_sombra(Fc2(), _Args(), _KrQueNaoPodeSerUsado(),
                                  ['nvidia'], [['x']]) is None


def test_gancho_do_ciclo_so_age_se_o_atributo_existe():
    # o gancho e uma unica consulta por getattr com default None
    assert "_ss = getattr(llm, 'seletor_sombra', None)" in SRC
    assert SRC.count('_ss.tick(cycle_id, symbol)') == 1


def test_fabrica_atribui_none_por_padrao():
    assert '_fc.seletor_sombra = _liga_seletor_sombra(' in SRC
