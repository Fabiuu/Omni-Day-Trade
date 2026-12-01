"""v22x37zz16 (decisão registrada, soak 23:15): fallback sem voto da borda
NAO compra. Sem par com voto da borda o runner loga fallback_sem_voto e
segue; o fallback com voto da borda (voto_borda) continua."""
import inspect

import scripts.aceite_1_live_demo as runner


def _fonte_run():
    return inspect.getsource(runner.run)


def test_run_nao_usa_mais_desempate_eurusd_sem_voto():
    src = _fonte_run()
    assert '_par_eurusd(' not in src
    assert '_lado_ultimo_candle_fechado(' not in src
    assert "'sem_par_aprovado_ultimo_candle'" not in src


def test_run_loga_fallback_sem_voto_com_gatilho():
    src = _fonte_run()
    assert "gate_reason='fallback_sem_voto'" in src
    assert 'fallback_gatilho' in src


def test_fallback_com_voto_da_borda_segue():
    ordem = ['frxAUDCAD', 'frxEURUSD']
    ap = {'frxEURUSD': dict(direction='PUT', collected={'c': 1},
                            selection='sel')}
    esc = runner._escolhe_candidato_fallback(ordem, ap)
    assert esc == ('frxEURUSD', 'PUT', {'c': 1}, 'sel', 'voto_borda')
    assert runner._escolhe_candidato_fallback(ordem, {}) is None


def test_binder_fallback_b_intacto():
    src = _fonte_run()
    assert '_espera_reancora_fallback(' in src
    assert "'fallback_reancora_aguarda'" in src


# --- prova de comportamento: fallback com quorum 0 NAO compra ---
import importlib.util
from pathlib import Path

import pytest

_TIMER = Path(__file__).with_name('test_v22x37b_timer_e8.py')
_spec = importlib.util.spec_from_file_location('aceite1_timer_zz16', _TIMER)
tmr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tmr)


@pytest.mark.asyncio
async def test_fallback_quorum_zero_sem_voto_nao_compra(
        tmp_path, monkeypatch, capsys):
    # Cenario 'excecao': o pipeline da borda sai sem dispatch e sem
    # nenhum par com voto aprovado; a fila esgota e cai no fallback com
    # quorum 0. Regra: nenhuma ordem, nenhum dispatch, nenhum
    # FALLBACK_FORCADO; so a linha fallback_sem_voto.
    code, out, linhas = await tmr._run_cenario_saida(
        tmp_path, monkeypatch, capsys, 'excecao')
    assert out.get('orders_sent', 0) == 0, out
    assert out.get('status') != 'settled', out
    razoes = [l.get('gate_reason') for l in linhas]
    assert 'fallback_sem_voto' in razoes, razoes
    assert 'FALLBACK_FORCADO' not in razoes, razoes
    assert 'dispatch_validated' not in razoes, razoes
    assert not any(l.get('quorum_forcado') for l in linhas), linhas
    # Prova de que o RAMO foi alcancado no fluxo real (nao e zero
    # natural): o pipeline saiu por excecao e a fila esgotou.
    assert 'pipeline_excecao' in razoes, razoes
    sv = [l for l in linhas if l.get('gate_reason') == 'fallback_sem_voto']
    assert sv[0].get('fallback_gatilho') == 'fila_esgotada', sv
