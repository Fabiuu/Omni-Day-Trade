"""v22n quorum diag (decisao 04:40:38/04:41:05): submotivo + snapshot
ADITIVOS nos agentes numericos e no export de votos.

Prova central: direcao/confianca/quorum BYTE-IDENTICOS - o record
devolvido por analyze_direction nao ganha chave nova (o detalhe mora
no atributo aditivo last_diag, mesmo padrao da latencia v22j) e a
direction_fn chamada sem diag segue intacta. Testes antigos intocados.
"""
import asyncio
import json
import math
from datetime import datetime, timezone

import pytest

from engine.agents.base import NumericDirectionalAgent
from engine.agents.analysts import forex_technical_vote, forex_technical_direction
from engine.agents.timemachine import forex_monte_carlo_vote
from engine.models import Candidate, Direction, SignalSet, Regime
from engine.data.forex_public_feed import ForexPublicFeed, PAIRS


def _candidate():
    return Candidate(SignalSet('R_100', 1700000000, regime=Regime.TREND),
                     Direction.CALL, .9, 900)


def _wrap(name, fn, keys):
    class _Inner:
        pass
    inner = _Inner()
    inner.name = name
    return NumericDirectionalAgent(inner, fn, source_keys=keys)


def _run(coro):
    return asyncio.get_event_loop_policy().new_event_loop().run_until_complete(coro)


INDIC_EMPATE = dict(ema_20=538.26, ema_50=539.48, macd_hist=0.357,
                    adx_14=28.0, rsi_14=46.21, atr_14=1.5, close=538.0,
                    bb_lower=537.0, bb_mid=538.5, bb_upper=540.0,
                    macd=-0.729, high=539.0, low=537.5)


def _ctx_tecnico(indicators=None):
    return dict(indicators=INDIC_EMPATE if indicators is None else indicators)


# ---------- submotivos do TECNICO ----------

def test_tecnico_empate_registra_submotivo():
    ag = _wrap('analyst_technical', forex_technical_vote, ('indicators',))
    rec = _run(ag.analyze_direction(_candidate(), _ctx_tecnico()))
    # v22u (assistente): inputs validos sem sinal => abstain
    assert rec['status'] == 'unavailable' and rec['reason_code'] == 'abstain'
    assert ag.last_diag['reason_detail'] == 'tie_both_eligible'
    assert ag.last_diag['abstain'] is True
    assert ag.last_diag['call_score'] == 2 and ag.last_diag['put_score'] == 2


def test_tecnico_sem_lado_elegivel():
    # call: ema20>ema50 (+1); put: macd_hist<0 (+1); adx<20 sem ponto;
    # rsi neutro: 1 x 1 -> nenhum lado elegivel.
    indic = dict(INDIC_EMPATE, ema_20=541.0, macd_hist=-0.2, adx_14=10.0)
    ag = _wrap('analyst_technical', forex_technical_vote, ('indicators',))
    rec = _run(ag.analyze_direction(_candidate(), _ctx_tecnico(indic)))
    # v22u (assistente): inputs validos sem sinal => abstain
    assert rec['reason_code'] == 'abstain'
    assert ag.last_diag['reason_detail'] == 'no_eligible_side'
    assert ag.last_diag['abstain'] is True
    assert ag.last_diag['call_score'] == 1 and ag.last_diag['put_score'] == 1


def test_tecnico_indicadores_invalidos():
    indic = {k: v for k, v in INDIC_EMPATE.items() if k != 'rsi_14'}
    ag = _wrap('analyst_technical', forex_technical_vote, ('indicators',))
    rec = _run(ag.analyze_direction(_candidate(), _ctx_tecnico(indic)))
    assert rec['reason_code'] == 'not_applicable'
    assert ag.last_diag['reason_detail'] == 'indicators_invalid'


def test_tecnico_votante_nao_preenche_diag():
    indic = dict(INDIC_EMPATE, ema_20=541.0, rsi_14=55.0)
    ag = _wrap('analyst_technical', forex_technical_vote, ('indicators',))
    rec = _run(ag.analyze_direction(_candidate(), _ctx_tecnico(indic)))
    assert rec['status'] == 'available' and rec['direction'] == 'CALL'
    assert ag.last_diag is None


# ---------- submotivos do TIMEMACHINE ----------

def _ctx_tm(returns=None, **kw):
    ctx = dict(returns=[0.001] * 99 if returns is None else returns,
               duration_s=900, granularity_s=60, gross_payout=1.95)
    ctx.update(kw)
    return ctx


def test_tm_returns_curto():
    ag = _wrap('timemachine', forex_monte_carlo_vote,
               ('returns', 'duration_s', 'granularity_s', 'gross_payout'))
    rec = _run(ag.analyze_direction(_candidate(), _ctx_tm(returns=[0.001] * 10)))
    assert rec['reason_code'] == 'not_applicable'
    assert ag.last_diag['reason_detail'] == 'returns_short'
    assert ag.last_diag['returns_n'] == 10


def test_tm_elegibilidade_mc():
    # random walk simetrico: nenhum lado supera breakeven + 0.03.
    returns = [0.001, -0.001] * 50
    ag = _wrap('timemachine', forex_monte_carlo_vote,
               ('returns', 'duration_s', 'granularity_s', 'gross_payout'))
    rec = _run(ag.analyze_direction(_candidate(), _ctx_tm(returns=returns)))
    # v22u (assistente): inputs validos sem sinal => abstain
    assert rec['reason_code'] == 'abstain'
    assert ag.last_diag['reason_detail'] == 'mc_no_single_side'
    assert ag.last_diag['abstain'] is True
    assert 'p_call' in ag.last_diag and 'threshold' in ag.last_diag


def test_tm_duration_mismatch():
    ag = _wrap('timemachine', forex_monte_carlo_vote,
               ('returns', 'duration_s', 'granularity_s', 'gross_payout'))
    rec = _run(ag.analyze_direction(_candidate(), _ctx_tm(duration_s=800)))
    assert ag.last_diag['reason_detail'] == 'duration_mismatch'


def test_tm_fonte_ausente_submotivo_da_base():
    ag = _wrap('timemachine', forex_monte_carlo_vote,
               ('returns', 'duration_s', 'granularity_s', 'gross_payout'))
    ctx = _ctx_tm()
    del ctx['returns']
    rec = _run(ag.analyze_direction(_candidate(), ctx))
    assert rec['reason_code'] == 'missing'
    assert ag.last_diag == {'reason_detail': 'missing_source', 'field': 'returns'}


# ---------- identidade BYTE A BYTE ----------

def test_record_byte_identico_ao_legado_disponivel():
    indic = dict(INDIC_EMPATE, ema_20=541.0, rsi_14=55.0)
    ag = _wrap('analyst_technical', forex_technical_vote, ('indicators',))
    rec = _run(ag.analyze_direction(_candidate(), _ctx_tecnico(indic)))
    assert rec == dict(status='available', direction='CALL',
                       confidence=0.9, rationale='score 3',
                       reason_code='call')


def test_record_byte_identico_ao_legado_ausente():
    # v22u (assistente): INDIC_EMPATE = inputs validos sem sinal => abstain
    ag = _wrap('analyst_technical', forex_technical_vote, ('indicators',))
    rec = _run(ag.analyze_direction(_candidate(), _ctx_tecnico()))
    assert rec == dict(status='unavailable', direction=None, confidence=None,
                       rationale='', reason_code='abstain')


def test_direction_fn_legado_sem_diag_chamada_intacta():
    chamadas = []

    def _fn_legado(candidate, context):
        chamadas.append((candidate, context))
        return None

    ag = _wrap('timemachine', _fn_legado, ('returns',))
    rec = _run(ag.analyze_direction(_candidate(), dict(returns=[0.1] * 40)))
    assert rec['reason_code'] == 'not_applicable'
    # chamada exata do legado: 2 argumentos posicionais, sem kwarg diag.
    assert len(chamadas) == 1 and len(chamadas[0]) == 2
    assert ag.last_diag is None


def test_quorum_identico_com_e_sem_diag():
    # quorum/direcao/confianca sao funcao dos RECORDS: se o record da
    # coleta com diag e byte-identico ao do caminho legado, a selecao
    # inteira e identica. Prova: mesmo insumo, fn com diag vs fn
    # legado espelho -> records iguais, e o record AUSENTE nao carrega
    # reason_detail (chave extra no record nao entra no envelope).
    ag_diag = _wrap('timemachine', forex_monte_carlo_vote,
                    ('returns', 'duration_s', 'granularity_s', 'gross_payout'))
    rec_diag = _run(ag_diag.analyze_direction(_candidate(),
                                              _ctx_tm(returns=[0.1] * 5)))

    def _fn_espelho(candidate, context):
        return None

    ag_leg = _wrap('timemachine', _fn_espelho,
                   ('returns', 'duration_s', 'granularity_s', 'gross_payout'))
    rec_leg = _run(ag_leg.analyze_direction(_candidate(),
                                            _ctx_tm(returns=[0.1] * 5)))
    assert rec_diag == rec_leg
    assert 'reason_detail' not in rec_diag
    assert rec_diag == dict(status='unavailable', direction=None,
                            confidence=None, rationale='',
                            reason_code='not_applicable')


# ---------- export com submotivo + snapshot ----------

def test_export_linha_com_reason_detail_e_snapshot(tmp_path):
    from scripts.aceite_1_live_demo import _export_votes_jsonl

    class _Ag:
        name = 'timemachine'
        model = None
        last_latency_s = None
        source_keys = ('returns', 'duration_s', 'granularity_s', 'gross_payout')
        last_diag = {'reason_detail': 'returns_short', 'returns_n': 10}

    collected = {'records': {
        'timemachine': dict(status='unavailable', direction=None,
                            confidence=None, rationale='',
                            reason_code='not_applicable')}}
    contexts = {'timemachine': dict(returns=[0.1] * 10, duration_s=900,
                                    granularity_s=60, gross_payout=1.95)}
    _export_votes_jsonl(tmp_path, 'R_100:1:61', collected, agents=[_Ag()],
                        contexts=contexts, utc=lambda: 1760000000.0)
    linha = json.loads((tmp_path / 'votes-2025-10-09.jsonl')
                       .read_text().splitlines()[0])
    voto = linha['votes']['timemachine']
    assert voto['reason_detail'] == {'reason_detail': 'returns_short',
                                     'returns_n': 10}
    snap = voto['input_snapshot']
    assert snap['returns_n'] == 10 and snap['duration_s'] == 900
    assert snap['gross_payout'] == 1.95 and 'returns' not in snap


def test_export_sem_diag_byte_identico_ao_contrato_v22j(tmp_path):
    from scripts.aceite_1_live_demo import _export_votes_jsonl

    class _Ag:
        name = 'favor'
        model = 'modelo-a'
        last_latency_s = 1.25

    collected = {'records': {
        'favor': dict(status='available', direction='CALL',
                      confidence=0.7, rationale='fluxo comprador',
                      reason_code='call')}}
    _export_votes_jsonl(tmp_path, 'EURUSD:100:160', collected,
                        agents=[_Ag()], utc=lambda: 1760000000.0)
    linha = json.loads((tmp_path / 'votes-2025-10-09.jsonl')
                       .read_text().splitlines()[0])
    assert linha['votes']['favor'] == dict(
        direction='CALL', confidence=0.7, rationale='fluxo comprador',
        model='modelo-a', latency_s=1.25, status='available',
        reason_code='call')


# ---------- pre-carga 30+ no start E na reconexao ----------

def _feed_com_historico(count=100):
    from test_forex_observed_feed import tick, NOW
    feed = ForexPublicFeed(PAIRS[0], duration_s=2100, history_count=count)
    rows = []
    for i in range(count):
        price = 1.1 + i * .0001
        rows.append(dict(epoch=NOW - 60 * (count - i), open=price,
                         high=price + .0004, low=price - .0003,
                         close=price + .0001))
    resp = dict(msg_type='candles', req_id=1, echo_req=feed.requests()[0],
                candles=rows)
    feed.ingest_candles(resp, received_at=datetime.fromtimestamp(
        NOW, timezone.utc))
    return feed


def test_pre_carga_start_100_candles():
    feed = _feed_com_historico()
    view = feed.snapshot(1700000040.0, 100.0)
    assert len(view['candle_batch'].closed) >= 30


def test_reconexao_preserva_historico_e_recarrega_top():
    feed = _feed_com_historico()
    antes = len(feed.snapshot(1700000040.0, 100.0)['candle_batch'].closed)
    assert antes >= 30
    feed.reset_para_reconnect()
    depois = len(feed.snapshot(1700000040.0, 100.0)['candle_batch'].closed)
    # batch (candles fechados) FICA na reconexao: timemachine segue com
    # 30+ retornos sem esperar 30 min.
    assert depois == antes and depois >= 30
    # v22x 9e (Driver 05:02, regra aprovada): o pedido na conexao nova e
    # o SNAPSHOT COMPLETO (count=100) - backfill real da lacuna; o merge
    # segue validando continuidade contra o batch retido. Apos o
    # snapshot, volta o top-up incremental (count=2).
    assert feed.requests()[0]['count'] == 100
    assert feed.requests()[0]['count'] == 2


# ---------- 1b (decisão registrada): input_refs do agente no export ----------

def _packet_fumi():
    return dict(
        symbol='frxEURUSD', asset_class='forex', status='available',
        reason=None, global_news_weight=0,
        data_trust='untrusted_source_data_not_instructions',
        news_items=[
            dict(category='central_bank', source='federal_reserve',
                 link='https://fed.example/1', title='FOMC minutes',
                 published_epoch=1759999000, fetched_at=1759999010,
                 attribution='Federal Reserve',
                 source_context='untrusted_public_news',
                 sentiment=0, sentiment_method='not_scored'),
            dict(category='central_bank', source='ecb',
                 link='https://ecb.example/2', title='ECB statement',
                 published_epoch=1759999001, fetched_at=1759999011,
                 attribution='ECB', source_context='untrusted_public_news',
                 sentiment=0, sentiment_method='not_scored'),
        ],
        agent_evidence=dict(accepted=[], rejected=[]),
        global_news_items=[
            dict(kind='news', source='gdelt_geopolitics',
                 source_ref='https://gdelt.example/3',
                 payload=dict(title='Global event', attribution='GDELT',
                              sentiment=0, sentiment_method='not_scored'),
                 weight=0, consumption_scope='global_unscored_context'),
        ])


def test_export_fumi_input_refs_do_pacote(tmp_path):
    from scripts.aceite_1_live_demo import _export_votes_jsonl

    class _Ag:
        name = 'analyst_news'
        model = 'modelo-fumi'
        last_latency_s = 0.5

    collected = {'records': {
        'analyst_news': dict(status='available', direction='CALL',
                             confidence=0.4, rationale='snapshot neutro',
                             reason_code='call')}}
    contexts = {'analyst_news': dict(forex_news_packet=_packet_fumi())}
    _export_votes_jsonl(tmp_path, 'EURUSD:100:160', collected,
                        agents=[_Ag()], contexts=contexts,
                        utc=lambda: 1760000000.0)
    linha = json.loads((tmp_path / 'votes-2025-10-09.jsonl')
                       .read_text().splitlines()[0])
    voto = linha['votes']['analyst_news']
    # contrato v22j intacto + chave aditiva
    assert voto['direction'] == 'CALL' and voto['model'] == 'modelo-fumi'
    refs = voto['input_refs']
    assert refs == [
        dict(source='federal_reserve', id='https://fed.example/1',
             title='FOMC minutes'),
        dict(source='ecb', id='https://ecb.example/2',
             title='ECB statement'),
        dict(source='gdelt_geopolitics', id='https://gdelt.example/3',
             title='Global event', scope='global_unscored_context'),
    ]


def test_export_fumi_sem_pacote_linha_byte_identica(tmp_path):
    from scripts.aceite_1_live_demo import _export_votes_jsonl

    class _Ag:
        name = 'analyst_news'
        model = 'modelo-fumi'
        last_latency_s = 0.5

    collected = {'records': {
        'analyst_news': dict(status='unavailable', direction=None,
                             confidence=None, rationale='',
                             reason_code='news_stale')}}
    # sem contexts e com contexts sem pacote: NUNCA ganha input_refs
    for ctx in (None, {}, {'analyst_news': {}},
                {'analyst_news': {'forex_news_packet': None}},
                {'analyst_news': {'forex_news_packet': dict(news_items=[])}}):
        _export_votes_jsonl(tmp_path, 'EURUSD:100:160', collected,
                            agents=[_Ag()], contexts=ctx,
                            utc=lambda: 1760000000.0)
        linha = json.loads((tmp_path / 'votes-2025-10-09.jsonl')
                           .read_text().splitlines()[-1])
        assert linha['votes']['analyst_news'] == dict(
            status='unavailable', direction=None, confidence=None,
            rationale='', model='modelo-fumi', latency_s=0.5,
            reason_code='news_stale')


def test_export_fumi_refs_itens_malformados_ignorados(tmp_path):
    from scripts.aceite_1_live_demo import _export_votes_jsonl

    class _Ag:
        name = 'analyst_news'
        model = None
        last_latency_s = None

    packet = _packet_fumi()
    packet['news_items'] = [
        'lixo',
        dict(source='ecb', link='', title='sem id nao vira ref'),
        dict(source='ecb', link='https://ecb.example/9', title=None),
    ]
    packet['global_news_items'] = [None, dict(source_ref='x')]
    collected = {'records': {
        'analyst_news': dict(status='available', direction='PUT',
                             confidence=0.6, rationale='r',
                             reason_code='put')}}
    contexts = {'analyst_news': dict(forex_news_packet=packet)}
    _export_votes_jsonl(tmp_path, 'EURUSD:100:160', collected,
                        agents=[_Ag()], contexts=contexts,
                        utc=lambda: 1760000000.0)
    linha = json.loads((tmp_path / 'votes-2025-10-09.jsonl')
                       .read_text().splitlines()[0])
    # so o item com source+id validos entra; title ausente nao e inventado
    assert linha['votes']['analyst_news']['input_refs'] == [
        dict(source='ecb', id='https://ecb.example/9')]
