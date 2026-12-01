"""v22x37zz17 (decisão registrada): no_quorum do DEMO 96 com ZERO votos nao
compra (no_quorum_sem_voto). Fluxo real do runner, com controle
positivo: o MESMO cenario COMPRA quando o guard enxerga 1 voto, entao o
zero de ordens vem do guard e nao do acaso do cenario."""
import importlib.util
from pathlib import Path

import pytest

import scripts.aceite_1_live_demo as runner

_TIMER = Path(__file__).with_name('test_v22x37b_timer_e8.py')
_spec = importlib.util.spec_from_file_location('aceite1_timer_zz17', _TIMER)
tmr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tmr)


def test_votos_disponiveis_conta_so_call_put_available():
    f = runner._votos_disponiveis_demo96
    assert f(None) == 0 and f({}) == 0
    assert f({'a': {'status': 'missing', 'action': 'CALL'}}) == 0
    assert f({'a': {'status': 'available', 'action': 'ABSTAIN'}}) == 0
    assert f({'a': {'status': 'available', 'action': 'PUT'},
              'b': {'status': 'available', 'action': 'CALL'}}) == 2


@pytest.mark.asyncio
async def test_no_quorum_zero_votos_nao_compra_fluxo_real(
        tmp_path, monkeypatch, capsys):
    code, out, linhas = await tmr._run_cenario_saida(
        tmp_path, monkeypatch, capsys, 'orcamento')
    razoes = [l.get('gate_reason') for l in linhas]
    assert 'no_quorum' in razoes, razoes
    assert 'no_quorum_sem_voto' in razoes, razoes
    # Na 1a borda (zero votos) nao ha compra. Uma compra posterior so
    # vem de borda seguinte com quorum real (>= 1 voto), nunca com 0.
    i_sv = razoes.index('no_quorum_sem_voto')
    assert 'dispatch_validated' not in razoes[:i_sv], razoes
    assert not any(l.get('approved') and l.get('quorum') == 0
                   for l in linhas), linhas
    assert not any(l.get('quorum_forcado') for l in linhas), linhas
    assert all((l.get('quorum') or 0) >= 1 for l in linhas
               if l.get('approved') and 'quorum' in l), linhas


@pytest.mark.asyncio
async def test_controle_positivo_com_voto_o_mesmo_cenario_compra(
        tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(runner, '_votos_disponiveis_demo96',
                        lambda records: 1)
    code, out, linhas = await tmr._run_cenario_saida(
        tmp_path, monkeypatch, capsys, 'orcamento')
    razoes = [l.get('gate_reason') for l in linhas]
    assert 'no_quorum_sem_voto' not in razoes, razoes
    assert out.get('orders_sent') == 1, out
    assert 'dispatch_validated' in razoes, razoes
