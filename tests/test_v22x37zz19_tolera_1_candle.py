"""v22x37zz19 (decisão registrada, opcao A, so DEMO): tolera no maximo 1 roll
de candle (o de E-60) com decisao pronta ate E-8. Cada ciclo grava a
idade do candle usado e a marca tolerancia_1_candle. Caso aceito, caso
de 2 rolls recusado, caso apos E-8 recusado, e fluxo real do runner."""
import importlib.util
from pathlib import Path

import pytest

import scripts.aceite_1_live_demo as runner

_TIMER = Path(__file__).with_name('test_v22x37b_timer_e8.py')
_spec = importlib.util.spec_from_file_location('aceite1_timer_zz19', _TIMER)
tmr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tmr)

E = 1000800
ANC = E - 120


def test_aceita_1_roll_ate_e8_e_devolve_idade_do_candle():
    f = runner._candle_roll_tolerado
    assert f(ANC, ANC + 60, E - 20.0, E) == 100.0
    assert f(ANC, ANC + 60, E - 8.0, E) == 112.0


def test_recusa_2_rolls():
    f = runner._candle_roll_tolerado
    assert f(ANC, ANC + 120, E - 20.0, E) is None
    assert f(ANC, ANC + 180, E - 20.0, E) is None


def test_recusa_decisao_depois_de_e8():
    f = runner._candle_roll_tolerado
    assert f(ANC, ANC + 60, E - 7.9, E) is None
    assert f(ANC, ANC + 60, E - 1.0, E) is None


def test_reserva_mede_prazo_pela_decisao_pronta_nao_pelo_tail():
    # Reproducao: decisao pronta em E-45, tail acorda em E-3.7 (espera
    # deliberada de frescor) com 1 roll: tolera. Decisao tardia, 2
    # rolls ou sem carimbo: recusa (fail-closed legado).
    f = runner._candle_roll_tolerado_reserva
    assert f(ANC, ANC + 60, E - 3.7, E, decisao_ts=E - 45.0) == 75.0
    assert f(ANC, ANC + 60, E - 3.7, E, decisao_ts=E - 4.0) is None
    assert f(ANC, ANC + 120, E - 3.7, E, decisao_ts=E - 45.0) is None
    assert f(ANC, ANC + 60, E - 3.7, E) is None
    assert f(ANC, ANC + 60, E - 3.7, E, decisao_ts=E + 10.0) is None


def test_sem_roll_ancora_ausente_ou_desabilitado_nao_tolera():
    f = runner._candle_roll_tolerado
    assert f(ANC, ANC, E - 20.0, E) is None
    assert f(None, ANC + 60, E - 20.0, E) is None
    assert f(ANC, None, E - 20.0, E) is None
    assert f(ANC, ANC + 60, E - 20.0, E, habilitado=False) is None
    assert f(ANC, True, E - 20.0, E) is None


@pytest.mark.asyncio
async def test_fluxo_real_roll_tolerado_nao_recusa_e_marca_o_log(
        tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(runner, '_cycle_candle_rolled', lambda a, b: True)
    monkeypatch.setattr(runner, '_candle_roll_tolerado',
                        lambda a, c, n, e, habilitado=None: 12.5)
    code, out, linhas = await tmr._run_cenario_saida(
        tmp_path, monkeypatch, capsys, 'candle_rolled')
    razoes = [l.get('gate_reason') for l in linhas]
    assert 'cycle_candle_rolled' not in razoes, razoes
    marcadas = [l for l in linhas if l.get('tolerancia_1_candle') == 'sim']
    assert marcadas, linhas
    assert all(l.get('candle_idade_s') == 12.5 for l in marcadas), marcadas


@pytest.mark.asyncio
async def test_fluxo_real_roll_nao_tolerado_recusa(
        tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(runner, '_cycle_candle_rolled', lambda a, b: True)
    monkeypatch.setattr(runner, '_candle_roll_tolerado',
                        lambda a, c, n, e, habilitado=None: None)
    code, out, linhas = await tmr._run_cenario_saida(
        tmp_path, monkeypatch, capsys, 'candle_rolled')
    razoes = [l.get('gate_reason') for l in linhas]
    assert 'cycle_candle_rolled' in razoes, razoes
    assert not any(l.get('tolerancia_1_candle') == 'sim' for l in linhas)
