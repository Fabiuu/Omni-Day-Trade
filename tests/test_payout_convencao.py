"""payout-convencao (decisao Fabin 2026-12-02 12:36): convencao UNICA de
payout TOTAL (stake+lucro; decisions.payout e total, confirmado no banco
real) nos tres pontos que assumiam taxa: raiden_guard_vol, knowledge/
prompt do LLM e portas binarias legadas (filters/orchestrator)."""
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
    # decisao do dono 12:43: fallback = piso 1.75 (mais estrito, ~57%),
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
