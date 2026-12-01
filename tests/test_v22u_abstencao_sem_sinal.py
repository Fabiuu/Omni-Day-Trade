"""v22u (o dono/assistente): inputs VALIDOS sem sinal direcional =>
abstencao registrada (reason_code 'abstain'), nunca not_applicable.
not_applicable fica reservado a input ruim/ausente.
"""
import asyncio

from engine.agents.analysts import forex_technical_vote
from engine.agents.timemachine import forex_monte_carlo_vote
from engine.agents.base import NumericDirectionalAgent
from engine.models import Candidate, Direction, SignalSet, Regime


def _cand(direction=Direction.CALL):
    return Candidate(SignalSet('frxEURUSD', 1700000000, regime=Regime.TREND),
                     direction, .9, 900)


def _run(coro):
    return asyncio.get_event_loop_policy().new_event_loop().run_until_complete(coro)


INDIC_EMPATE = dict(ema_20=538.26, ema_50=539.48, macd_hist=0.357,
                    adx_14=28.0, rsi_14=46.21, atr_14=1.5, close=538.0,
                    bb_lower=537.0, bb_mid=538.5, bb_upper=540.0,
                    macd=-0.729, high=539.0, low=537.5)


def _wrap(name, fn, keys):
    class _Inner:
        pass
    inner = _Inner()
    inner.name = name
    return NumericDirectionalAgent(inner, fn, source_keys=keys)


def test_tecnico_empate_abstem():
    ag = _wrap('analyst_technical', forex_technical_vote, ('indicators',))
    rec = _run(ag.analyze_direction(_cand(), dict(indicators=INDIC_EMPATE)))
    assert rec['status'] == 'unavailable' and rec['reason_code'] == 'abstain'
    assert ag.last_diag['abstain'] is True
    assert ag.last_diag['reason_detail'] == 'tie_both_eligible'


def test_tecnico_sem_lado_abstem():
    indic = dict(INDIC_EMPATE, ema_20=541.0, macd_hist=-0.2, adx_14=10.0)
    ag = _wrap('analyst_technical', forex_technical_vote, ('indicators',))
    rec = _run(ag.analyze_direction(_cand(), dict(indicators=indic)))
    assert rec['reason_code'] == 'abstain'
    assert ag.last_diag['reason_detail'] == 'no_eligible_side'


def test_tecnico_input_ruim_segue_not_applicable():
    indic = {k: v for k, v in INDIC_EMPATE.items() if k != 'rsi_14'}
    ag = _wrap('analyst_technical', forex_technical_vote, ('indicators',))
    rec = _run(ag.analyze_direction(_cand(), dict(indicators=indic)))
    assert rec['reason_code'] == 'not_applicable'
    assert ag.last_diag.get('abstain') is not True
    assert ag.last_diag['reason_detail'] == 'indicators_invalid'


def test_tm_sem_lado_abstem():
    returns = [0.001, -0.001] * 50
    ag = _wrap('timemachine', forex_monte_carlo_vote,
               ('returns', 'duration_s', 'granularity_s', 'gross_payout'))
    rec = _run(ag.analyze_direction(_cand(), dict(
        returns=returns, duration_s=900, granularity_s=60, gross_payout=1.95)))
    assert rec['reason_code'] == 'abstain'
    assert ag.last_diag['abstain'] is True
    assert ag.last_diag['reason_detail'] == 'mc_no_single_side'


def test_tm_input_ruim_segue_not_applicable():
    ag = _wrap('timemachine', forex_monte_carlo_vote,
               ('returns', 'duration_s', 'granularity_s', 'gross_payout'))
    rec = _run(ag.analyze_direction(_cand(), dict(
        returns=[0.001] * 10, duration_s=900, granularity_s=60,
        gross_payout=1.95)))
    assert rec['reason_code'] == 'not_applicable'
    assert ag.last_diag.get('abstain') is not True
    assert ag.last_diag['reason_detail'] == 'returns_short'


def test_tecnico_sem_diag_legado_intacto():
    # sem diag (chamada legada) o retorno direto continua None no empate
    assert forex_technical_vote(_cand(), dict(indicators=INDIC_EMPATE)) is None


def test_tm_sem_diag_legado_intacto():
    assert forex_monte_carlo_vote(_cand(), dict(
        returns=[0.001, -0.001] * 50, duration_s=900, granularity_s=60,
        gross_payout=1.95)) is None


def test_duas_bordas_seguidas_sinal_depois_empate():
    # (assistente: teste de 2 bordas seguidas) Borda 1 com sinal
    # (CALL), borda 2 neutra: a 2a ABSTEM (nunca not_applicable) e a
    # decisao da 1a nao vaza para a 2a.
    ag = _wrap('analyst_technical', forex_technical_vote, ('indicators',))
    indic_sinal = dict(INDIC_EMPATE, ema_20=541.0, rsi_14=55.0)
    b1 = _run(ag.analyze_direction(_cand(), dict(indicators=indic_sinal)))
    assert b1['status'] == 'available' and b1['direction'] == 'CALL'
    b2 = _run(ag.analyze_direction(_cand(), dict(indicators=INDIC_EMPATE)))
    assert b2['status'] == 'unavailable' and b2['reason_code'] == 'abstain'
    assert b2['direction'] is None
    # e o contrario: empate depois sinal
    ag2 = _wrap('analyst_technical', forex_technical_vote, ('indicators',))
    c1 = _run(ag2.analyze_direction(_cand(), dict(indicators=INDIC_EMPATE)))
    assert c1['reason_code'] == 'abstain'
    c2 = _run(ag2.analyze_direction(_cand(), dict(indicators=indic_sinal)))
    assert c2['status'] == 'available' and c2['direction'] == 'CALL'
