"""payout-convencao: convencao UNICA de payout TOTAL (stake+lucro;
decisions.payout e total, confirmado no banco real) nos tres pontos que
assumiam taxa: raiden_guard_vol, knowledge/prompt do LLM e portas
binarias legadas (filters/orchestrator). Ver docs da convencao."""
import json
import math

import pytest

from engine.data.agent_learning import raiden_guard_vol
from engine.signals.filters import (break_even_win_rate,
                                    min_acceptable_payout)
import scripts.aceite_1_live_demo as runner


def test_raiden_breakeven_usa_payout_total(tmp_path):
    out = raiden_guard_vol(tmp_path, regime_atual='volatile',
                           payout_medio=1.9)
    # 1/1.9 = 52.63%; com margem 5% -> 50.0%
    assert out['breakeven_ref'] == pytest.approx(
        (1.0 / 1.9) * 0.95, abs=1e-6)


def test_raiden_default_e_o_piso_nao_a_media(tmp_path, caplog):
    # decisao registrada: fallback = piso 1.75 (mais estrito, ~57%),
    # nunca a media 1.85; e o fallback e logado
    import logging
    with caplog.at_level(logging.WARNING, logger='odt.cadeia'):
        out = raiden_guard_vol(tmp_path, regime_atual='volatile')
    assert out['breakeven_ref'] == pytest.approx(
        (1.0 / 1.75) * 0.95, abs=1e-6)
    assert out['breakeven_ref'] != pytest.approx(
        (1.0 / 1.85) * 0.95, abs=1e-6)
    assert 'raiden_payout_fallback' in caplog.text
    assert 'sem_payout_real' in caplog.text


def test_raiden_taxa_contaminada_cai_no_piso_com_log(tmp_path, caplog):
    # 0.95 e taxa (< 1): invalido como total -> piso 1.75, nunca afrouxa
    import logging
    with caplog.at_level(logging.WARNING, logger='odt.cadeia'):
        out = raiden_guard_vol(tmp_path, regime_atual='volatile',
                               payout_medio=0.95)
    assert out['breakeven_ref'] == pytest.approx(
        (1.0 / 1.75) * 0.95, abs=1e-6)
    assert 'payout_invalido' in caplog.text


class _Feed:
    def __init__(self, p):
        self._odt_gross_payout = p


def test_payout_total_medio_feeds():
    feeds = {'a': _Feed(1.8), 'b': _Feed(1.9), 'c': _Feed(None),
             'd': _Feed(0.85)}
    assert runner._payout_total_medio_feeds(feeds) == pytest.approx(1.85)
    assert runner._payout_total_medio_feeds({}) is None
    assert runner._payout_total_medio_feeds(None) is None


def test_knowledge_sem_formula_da_taxa():
    import engine.agents.knowledge as k
    import inspect
    src = inspect.getsource(k)
    assert '1/(1+payout)' not in src
    assert '1/payout_total' in src


def test_prompt_mostra_breakeven_calculado():
    from engine.agents.prompts import build_user_prompt
    ctx = dict(symbol='frxEURUSD', direction='CALL', payout=1.82,
               duration_s=60, regime='volatile', indicators={})
    txt = build_user_prompt(ctx)
    assert 'Breakeven: 54.9%' in txt
    # payout invalido: mostra bruto, sem breakeven inventado
    ctx2 = dict(ctx, payout=None)
    txt2 = build_user_prompt(ctx2)
    assert 'Breakeven:' not in txt2 and 'Payout: None' in txt2


def test_filters_binario_usa_total():
    assert break_even_win_rate(1.85) == pytest.approx(1.0 / 1.85)
    # taxa legada (< 1) e rejeitada pelo helper unico
    with pytest.raises(ValueError):
        break_even_win_rate(0.85)
    assert min_acceptable_payout() == pytest.approx(1.0 / 0.58)
    assert math.isinf(min_acceptable_payout(margin=0.6))


def test_lucro_vitoria_helper():
    from engine.storage.medidor_estatistica import lucro_vitoria
    assert lucro_vitoria(1.0, 1.85) == pytest.approx(0.85)
    assert lucro_vitoria(2.0, 1.8) == pytest.approx(1.6)
    with pytest.raises(ValueError):
        lucro_vitoria(1.0, 0.85)  # taxa rejeitada


def test_backtest_m15_pnl_congelado_identico():
    # regressão (regra registrada): o MESMO backtest fixo (dados
    # congelados) dá o MESMO P&L e win rate de antes da troca taxa->TOTAL
    from test_v22x37zx_backtest_m15 import _velas
    from engine.backtest import backtest_m15 as bt
    ops = bt.simula_par('frxEURUSD', _velas(), payout=1.85, stake=1.0)
    liq = [o for o in ops if o['result'] in ('win', 'loss')]
    assert liq, 'fixture congelada sem operações liquidadas'
    wins = 0
    for o in liq:
        esperado = 0.85 if o['result'] == 'win' else -1.0
        assert o['pnl'] == pytest.approx(esperado)
        wins += int(o['result'] == 'win')
    agg = bt._agrega(ops)
    assert agg['acerto'] == pytest.approx(wins / len(liq))
    assert agg['breakeven'] == pytest.approx(1.0 / 1.85)
    assert agg['pnl'] == pytest.approx(wins * 0.85 - (len(liq) - wins))


@pytest.mark.asyncio
async def test_gate_avalia_breakeven_do_piso_sem_payout_provider(tmp_path):
    # sem provider -> payout = piso 1.75 (fallback logado, nunca 0.0) e o
    # gate chega ao break_even_win_rate do PISO: fixture forte passa (1 voto)
    # e o journal registra payout_fallback origem=sem_payout_real
    from test_37_painel_orquestrador_stop import setup_db, FakeAgent
    from test_10_orquestrador import CANDLE_NOW
    from engine.orchestrator import Orchestrator
    from engine.models import Mode
    conn = setup_db(str(tmp_path / 'db.sqlite'))
    orch = Orchestrator(Mode.OBSERVE, clock=CANDLE_NOW, conn=conn,
                        symbols=['R_100'], agents=[FakeAgent()])
    await orch.run_cycle()
    votes = conn.execute(
        "SELECT COUNT(*) FROM votes WHERE agent_name NOT LIKE 'shadow:%'"
    ).fetchone()[0]
    assert votes == 1
    row = conn.execute(
        "SELECT payload FROM journal WHERE kind='payout_fallback'"
    ).fetchone()
    assert row is not None, 'fallback de payout nao foi ao journal'
    payload = json.loads(row[0])
    assert payload['origem'] == 'sem_payout_real'
    assert payload['valor'] == 1.75
    # a protecao contra payout invalido segue nos guards do record_decision
    # (0 < payout <= 5) — coberta por
    # test_numeric_approval_payout_invalido_sem_excecao


def test_numeric_approval_payout_invalido_sem_excecao(tmp_path):
    # guarda defensiva: payout inválido -> sem aprovação, sem exceção
    from test_37_painel_orquestrador_stop import setup_db
    from test_10_orquestrador import CANDLE_NOW
    from engine.orchestrator import Orchestrator
    from engine.models import Direction, Mode, Regime, SignalSet
    conn = setup_db(str(tmp_path / 'db.sqlite'))
    orch = Orchestrator(Mode.OBSERVE, clock=CANDLE_NOW, conn=conn,
                        symbols=['R_100'], agents=[])
    sig = SignalSet(symbol='R_100', epoch=1, indicators={'rsi': 50.0},
                    regime=Regime.TREND)
    assert orch._numeric_approval(sig, Direction.CALL, 0.0) is False
    assert orch._numeric_approval(sig, Direction.CALL, 0.9) is False
