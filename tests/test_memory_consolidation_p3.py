import json
"""P3 fatia 1: consolidação diária versionada, point-in-time, sem LLM."""
import sqlite3

from engine.agents import memory_consolidation as _mc
from engine.agents.memory_ledger import MemoryLedger
from tests._legacy_bound import BoundLedger


def _decl(fn):
    # modalidade cross_account declarada nos testes legados (sem binding)
    def w(*a, **k):
        if 'account_ref' not in k and 'cross_account' not in k:
            k['cross_account'] = True
        return fn(*a, **k)
    return w


consolidate_daily = _decl(_mc.consolidate_daily)
daily_stats_as_of = _decl(_mc.daily_stats_as_of)

SCOPE = dict(broker='deriv', product='options', contract_family='rise_fall',
             asset_class='synthetic_index', symbol='R_100', environment='demo',
             duration_s=120, granularity_s=60, provenance_class='demo_analysis')
DAY = 1_700_006_400  # inicio de um dia UTC


def _mk(t):
    return BoundLedger(sqlite3.connect(':memory:'), clock=lambda: t[0])


def _op(led, op, ts, won=None, arrive=None, t=None):
    led.capture_decision(operation_id=op, scope=dict(SCOPE),
                         snapshot={'direction': 'CALL'}, votes=[], decided_ts=ts)
    if won is None:
        return
    t[0] = arrive
    eid = led.record_verified_outcome(
        account_id='a', contract_id=int(op) + 1000, event_kind='settlement',
        payload={'won': won, 'epoch_close': ts + 60, 'signal_id': op})
    led.link_operation_outcome(
        operation_id=op, payload={'won': won, 'epoch_close': ts + 60,
                                  'profit': None, 'evidence': eid})


def test_estatisticas_com_denominador_e_indisponivel():
    t = [DAY + 10]
    led = _mk(t)
    _op(led, '1', DAY + 10, True, DAY + 100, t)
    t[0] = DAY + 20
    _op(led, '2', DAY + 20, False, DAY + 110, t)
    t[0] = DAY + 30
    _op(led, '3', DAY + 30)  # sem outcome
    t[0] = DAY + 500
    r = consolidate_daily(led, scope=SCOPE, period_start=DAY, cutoff_ts=DAY + 500)
    s = daily_stats_as_of(led, scope=SCOPE, period_start=DAY, as_of=DAY + 600)
    st = s['stats']
    assert (st['decisions'], st['settled'], st['wins'], st['losses'],
            st['unavailable']) == (3, 2, 1, 1, 1)
    assert st['win_rate'] == 0.5 and st['win_rate_denominator'] == 2
    assert st['win_rate_ci95'][0] < 0.5 < st['win_rate_ci95'][1]
    assert st['pnl'] is None
    assert s['manifest']['count'] == 3 and r['version'] == 1


def test_idempotente_e_nova_versao_com_dado_atrasado():
    t = [DAY + 10]
    led = _mk(t)
    _op(led, '1', DAY + 10, True, DAY + 100, t)
    t[0] = DAY + 200
    a = consolidate_daily(led, scope=SCOPE, period_start=DAY, cutoff_ts=DAY + 200)
    b = consolidate_daily(led, scope=SCOPE, period_start=DAY, cutoff_ts=DAY + 200)
    assert a['created'] and not b['created'] and a['derivation_id'] == b['derivation_id']
    # decisão atrasada chega e reconsolida: versão 2, v1 preservada
    t[0] = DAY + 300
    _op(led, '2', DAY + 250, False, DAY + 320, t)
    t[0] = DAY + 400
    c = consolidate_daily(led, scope=SCOPE, period_start=DAY, cutoff_ts=DAY + 400)
    assert c['created'] and c['version'] == 2
    n = led.conn.execute("SELECT COUNT(*) FROM memory_consolidations").fetchone()[0]
    assert n == 2


def test_point_in_time_nao_ve_versao_futura():
    t = [DAY + 10]
    led = _mk(t)
    _op(led, '1', DAY + 10, True, DAY + 100, t)
    t[0] = DAY + 200
    consolidate_daily(led, scope=SCOPE, period_start=DAY, cutoff_ts=DAY + 200)
    t[0] = DAY + 900
    _op(led, '2', DAY + 250, False, DAY + 910, t)
    t[0] = DAY + 1000
    consolidate_daily(led, scope=SCOPE, period_start=DAY, cutoff_ts=DAY + 1000)
    antes = daily_stats_as_of(led, scope=SCOPE, period_start=DAY, as_of=DAY + 500)
    depois = daily_stats_as_of(led, scope=SCOPE, period_start=DAY, as_of=DAY + 1100)
    assert antes['version'] == 1 and antes['stats']['decisions'] == 1
    assert depois['version'] == 2 and depois['stats']['decisions'] == 2
    assert daily_stats_as_of(led, scope=SCOPE, period_start=DAY, as_of=DAY + 50) is None


def test_cutoff_exclui_resultado_que_chegou_depois():
    t = [DAY + 10]
    led = _mk(t)
    _op(led, '1', DAY + 10, True, DAY + 900, t)  # outcome chega em 900
    t[0] = DAY + 1000
    consolidate_daily(led, scope=SCOPE, period_start=DAY, cutoff_ts=DAY + 500)
    s = daily_stats_as_of(led, scope=SCOPE, period_start=DAY, as_of=DAY + 1000)
    assert s['stats']['settled'] == 0 and s['stats']['unavailable'] == 1
    assert s['stats']['win_rate'] is None


def test_escopo_isolado_sem_cross_asset():
    t = [DAY + 10]
    led = _mk(t)
    _op(led, '1', DAY + 10, True, DAY + 100, t)
    outro = dict(SCOPE, symbol='BTCUSD')
    t[0] = DAY + 200
    consolidate_daily(led, scope=outro, period_start=DAY, cutoff_ts=DAY + 200)
    s = daily_stats_as_of(led, scope=outro, period_start=DAY, as_of=DAY + 300)
    assert s['stats']['decisions'] == 0 and s['stats']['win_rate'] is None


def test_reanalise_nao_infla_denominador():
    """Dev A: 2 snapshots da mesma operação + 1 settlement = 1 operação."""
    t = [DAY + 10]
    led = _mk(t)
    _op(led, '1', DAY + 10, True, DAY + 100, t)
    t[0] = DAY + 101
    led.capture_decision(operation_id='1', scope=dict(SCOPE),
                         snapshot={'direction': 'CALL', 'x': 2}, votes=[],
                         decided_ts=DAY + 101)
    t[0] = DAY + 300
    consolidate_daily(led, scope=SCOPE, period_start=DAY, cutoff_ts=DAY + 300)
    st = daily_stats_as_of(led, scope=SCOPE, period_start=DAY, as_of=DAY + 400)['stats']
    assert st['decisions'] == 2 and st['operations'] == 1
    assert st['settled'] == 1 and st['wins'] == 1
    assert st['win_rate_denominator'] == 1


def test_manifest_auditavel_intervalo_e_inputs_duraveis():
    t = [DAY + 10]
    led = _mk(t)
    _op(led, '1', DAY + 10, True, DAY + 100, t)
    t[0] = DAY + 200
    _op(led, '2', DAY + 200)
    t[0] = DAY + 300
    r = consolidate_daily(led, scope=SCOPE, period_start=DAY, cutoff_ts=DAY + 300)
    m = daily_stats_as_of(led, scope=SCOPE, period_start=DAY, as_of=DAY + 400)['manifest']
    assert m['min_captured_ts'] == DAY + 10 and m['max_captured_ts'] == DAY + 200
    assert m['min_ingested_ts'] <= m['max_ingested_ts']
    n = led.conn.execute(
        "SELECT COUNT(*) FROM memory_consolidation_inputs WHERE derivation_id=?",
        (r['derivation_id'],)).fetchone()[0]
    assert n == m['count'] == 2


def test_upgrade_de_software_gera_nova_derivacao(monkeypatch):
    import engine.agents.memory_consolidation as mc
    t = [DAY + 10]
    led = _mk(t)
    _op(led, '1', DAY + 10, True, DAY + 100, t)
    t[0] = DAY + 300
    a = consolidate_daily(led, scope=SCOPE, period_start=DAY, cutoff_ts=DAY + 300)
    monkeypatch.setattr(mc, 'SOFTWARE_VERSION', 'consolidation-next')
    b = mc.consolidate_daily(led, scope=SCOPE, period_start=DAY, cutoff_ts=DAY + 300, cross_account=True)
    assert b['created'] and b['version'] == a['version'] + 1
    assert daily_stats_as_of(led, scope=SCOPE, period_start=DAY,
                             as_of=DAY + 400)['software_version'] == 'consolidation-next'


def test_replay_historico_nao_vira_verdade_atual():
    """v1 (cutoff 300) -> dado atrasado -> v2 (cutoff 600). Replay do cutoff
    300 reconstrói a MESMA foto de v1 (anti-futuro por cutoff), então devolve
    v1 sem criar. Foto divergente em cutoff menor que o da última versão não
    vira versão nova (historical_replay_not_current)."""
    t = [DAY + 10]
    led = _mk(t)
    _op(led, '1', DAY + 10, True, DAY + 100, t)
    t[0] = DAY + 300
    a = consolidate_daily(led, scope=SCOPE, period_start=DAY, cutoff_ts=DAY + 300)
    t[0] = DAY + 400
    _op(led, '2', DAY + 350, False, DAY + 410, t)
    t[0] = DAY + 600
    b = consolidate_daily(led, scope=SCOPE, period_start=DAY, cutoff_ts=DAY + 600)
    assert b['created'] and b['version'] == 2
    # replay do cutoff antigo: mesma foto de v1 => devolve v1 (não cria)
    again = consolidate_daily(led, scope=SCOPE, period_start=DAY, cutoff_ts=DAY + 300)
    assert not again['created'] and again['derivation_id'] == a['derivation_id']
    n = led.conn.execute("SELECT COUNT(*) FROM memory_consolidations").fetchone()[0]
    assert n == 2
    assert daily_stats_as_of(led, scope=SCOPE, period_start=DAY,
                             as_of=DAY + 700)['version'] == 2


def test_correcao_de_outcome_nova_versao_point_in_time():
    """Repro dev A review-ee7: win em 100 -> v1 em 300; correção loss em 400
    -> v2 em 600; as_of 350 vê win/v1, as_of 700 vê loss/v2; replay do
    cutoff antigo devolve v1 sem criar."""
    t = [DAY + 10]
    led = _mk(t)
    _op(led, '1', DAY + 10, True, DAY + 100, t)
    t[0] = DAY + 300
    a = consolidate_daily(led, scope=SCOPE, period_start=DAY, cutoff_ts=t[0])
    t[0] = DAY + 400
    e = led.record_verified_outcome(
        account_id='a', contract_id=1001, event_kind='settlement',
        payload={'won': False, 'epoch_close': DAY + 70, 'signal_id': '1'})
    led.link_operation_outcome(
        operation_id='1', payload={'won': False, 'epoch_close': DAY + 70,
                                   'profit': None, 'evidence': e})
    t[0] = DAY + 600
    b = consolidate_daily(led, scope=SCOPE, period_start=DAY, cutoff_ts=t[0])
    before = daily_stats_as_of(led, scope=SCOPE, period_start=DAY, as_of=DAY + 350)
    after = daily_stats_as_of(led, scope=SCOPE, period_start=DAY, as_of=DAY + 700)
    assert before['version'] == 1 and before['stats']['wins'] == 1
    assert b['created'] and after['version'] == 2 and after['stats']['losses'] == 1
    r = consolidate_daily(led, scope=SCOPE, period_start=DAY, cutoff_ts=DAY + 300)
    assert not r['created'] and r['derivation_id'] == a['derivation_id']


def _op_profit(led, op, ts, won, profit, arrive, t):
    led.capture_decision(operation_id=op, scope=dict(SCOPE),
                         snapshot={'direction': 'CALL'}, votes=[], decided_ts=ts)
    t[0] = arrive
    close = ts + 60
    eid = led.record_verified_outcome(
        account_id='a', contract_id=int(op) + 1000, event_kind='settlement',
        payload={'won': won, 'epoch_close': close, 'profit': profit,
                 'currency': 'USD', 'signal_id': op})
    led.link_operation_outcome(
        operation_id=op, payload={'won': won, 'epoch_close': close,
                                  'profit': profit, 'evidence': eid})


def test_pnl_so_com_profit_real_e_drawdown():
    t = [DAY + 10]
    led = _mk(t)
    _op_profit(led, '1', DAY + 10, True, 0.9, DAY + 100, t)
    _op_profit(led, '2', DAY + 200, False, -1.0, DAY + 300, t)
    _op_profit(led, '3', DAY + 400, False, -1.0, DAY + 500, t)
    _op_profit(led, '4', DAY + 600, True, None, DAY + 700, t)  # profit ausente
    t[0] = DAY + 800
    consolidate_daily(led, scope=SCOPE, period_start=DAY, cutoff_ts=DAY + 800)
    pnl = daily_stats_as_of(led, scope=SCOPE, period_start=DAY,
                            as_of=DAY + 900)['stats']['pnl']
    usd = pnl['by_currency']['USD']
    assert pnl['known'] == 3 and pnl['unknown'] == 1 and pnl['complete'] is False
    assert usd['sum'] == -1.1
    assert usd['max_drawdown'] == 2.0 and usd['drawdown_partial'] is True


def test_semanal_e_mensal_alinhados_e_independentes():
    import pytest
    from datetime import datetime, timezone
    consolidate_period = _decl(_mc.consolidate_period)
    stats_as_of = _decl(_mc.stats_as_of)
    # 2023-11-13 00:00 UTC = segunda; mês: 2023-11-01
    monday = int(datetime(2023, 11, 13, tzinfo=timezone.utc).timestamp())
    first = int(datetime(2023, 11, 1, tzinfo=timezone.utc).timestamp())
    t = [monday + 10]
    led = _mk(t)
    _op_profit(led, '1', monday + 10, True, 0.9, monday + 100, t)
    _op_profit(led, '2', monday + 3 * 86400, False, -1.0, monday + 3 * 86400 + 100, t)
    t[0] = monday + 5 * 86400
    consolidate_period(led, 'weekly', scope=SCOPE, period_start=monday, cutoff_ts=t[0])
    consolidate_period(led, 'monthly', scope=SCOPE, period_start=first, cutoff_ts=t[0])
    w = stats_as_of(led, 'weekly', scope=SCOPE, period_start=monday, as_of=t[0] + 1)
    m = stats_as_of(led, 'monthly', scope=SCOPE, period_start=first, as_of=t[0] + 1)
    assert w['stats']['operations'] == 2 and w['stats']['pnl']['by_currency']['USD']['sum'] == -0.1
    assert m['stats']['operations'] == 2
    assert led.conn.execute("SELECT COUNT(DISTINCT kind) FROM memory_consolidations").fetchone()[0] == 2
    with pytest.raises(ValueError):
        consolidate_period(led, 'weekly', scope=SCOPE, period_start=monday + 86400)
    with pytest.raises(ValueError):
        consolidate_period(led, 'monthly', scope=SCOPE, period_start=monday)


def _pnl_case(proof_profit, link_profit, currency='USD'):
    t = [DAY + 10]
    led = _mk(t)
    led.capture_decision(operation_id='1', scope=dict(SCOPE),
                         snapshot={}, votes=[], decided_ts=DAY + 10)
    t[0] = DAY + 100
    pp = {'won': True, 'epoch_close': DAY + 70, 'signal_id': '1'}
    if proof_profit != 'ABSENT':
        pp['profit'] = proof_profit
    if currency:
        pp['currency'] = currency
    e = led.record_verified_outcome(account_id='a', contract_id=1001,
                                    event_kind='settlement', payload=pp)
    led.link_operation_outcome(
        operation_id='1', payload={'won': True, 'epoch_close': DAY + 70,
                                   'profit': link_profit, 'evidence': e})
    t[0] = DAY + 200
    consolidate_daily(led, scope=SCOPE, period_start=DAY, cutoff_ts=DAY + 200)
    return daily_stats_as_of(led, scope=SCOPE, period_start=DAY,
                             as_of=DAY + 300)['stats']


def test_pnl_profit_do_link_sem_prova_e_desconhecido():
    """Repro dev A: prova sem profit, link com 999999 => unknown, nunca soma."""
    st = _pnl_case('ABSENT', 999999)
    assert st['settled'] == 1 and st['pnl'] is None


def test_pnl_profit_invalido_bool_nan_inf_e_desconhecido():
    for bad in (True, float('nan'), float('inf')):
        assert _pnl_case(bad, bad)['pnl'] is None
    assert _pnl_case(0.9, True)['pnl'] is None  # link bool, prova ok => unknown


def test_pnl_divergencia_prova_link_derruba_outcome():
    st = _pnl_case(0.9, 1.5)
    assert st['settled'] == 0 and st['unavailable'] == 1 and st['pnl'] is None


def test_pnl_verificado_exige_prova_e_link_iguais_e_moeda():
    ok = _pnl_case(0.9, 0.9)['pnl']
    assert ok == {'by_currency': {'USD': {'sum': 0.9, 'known': 1,
                                          'max_drawdown': 0.0,
                                          'drawdown_partial': False}},
                  'known': 1, 'unknown': 0, 'complete': True}
    assert _pnl_case(0.9, 0.9, currency=None)['pnl'] is None  # sem moeda


def test_correcao_so_financeira_gera_nova_versao():
    t = [DAY + 10]
    led = _mk(t)
    led.capture_decision(operation_id='1', scope=dict(SCOPE), snapshot={},
                         votes=[], decided_ts=DAY + 10)

    def settle(profit, at):
        t[0] = at
        base = {'won': True, 'epoch_close': DAY + 70, 'signal_id': '1',
                'currency': 'USD', 'profit': profit}
        e = led.record_verified_outcome(account_id='a', contract_id=1001,
                                        event_kind='settlement', payload=base)
        led.link_operation_outcome(
            operation_id='1', payload={'won': True, 'epoch_close': DAY + 70,
                                       'profit': profit, 'evidence': e})
    settle(0.9, DAY + 100)
    t[0] = DAY + 200
    a = consolidate_daily(led, scope=SCOPE, period_start=DAY, cutoff_ts=DAY + 200)
    settle(0.8, DAY + 300)  # correção só financeira, won igual
    t[0] = DAY + 400
    b = consolidate_daily(led, scope=SCOPE, period_start=DAY, cutoff_ts=DAY + 400)
    assert b['created'] and b['version'] == a['version'] + 1
    s = daily_stats_as_of(led, scope=SCOPE, period_start=DAY, as_of=DAY + 500)
    assert s['stats']['pnl']['by_currency']['USD']['sum'] == 0.8
    s0 = daily_stats_as_of(led, scope=SCOPE, period_start=DAY, as_of=DAY + 250)
    assert s0['stats']['pnl']['by_currency']['USD']['sum'] == 0.9


def test_pnl_moedas_mistas_nao_somam():
    """Repro dev A: +10 USD e -10 EUR => grupos separados, nunca sum=0."""
    t = [DAY]
    led = _mk(t)
    for n, (pr, cur) in enumerate([(10, 'USD'), (-10, 'EUR')], start=1):
        t[0] = DAY + n * 100
        led.capture_decision(operation_id=str(n), scope=dict(SCOPE),
                             snapshot={}, votes=[], decided_ts=t[0])
        p = {'signal_id': str(n), 'won': pr > 0, 'epoch_close': t[0] + 60,
             'profit': pr, 'currency': cur}
        e = led.record_verified_outcome(account_id='a', contract_id=1000 + n,
                                        event_kind='settlement', payload=p)
        led.link_operation_outcome(
            operation_id=str(n), payload={'won': pr > 0, 'epoch_close': t[0] + 60,
                                          'profit': pr, 'evidence': e})
    t[0] = DAY + 1000
    consolidate_daily(led, scope=SCOPE, period_start=DAY, cutoff_ts=t[0])
    pnl = daily_stats_as_of(led, scope=SCOPE, period_start=DAY,
                            as_of=t[0])['stats']['pnl']
    assert pnl['by_currency']['USD']['sum'] == 10.0
    assert pnl['by_currency']['EUR']['sum'] == -10.0
    assert pnl['complete'] is True



def test_quebras_regime_e_agente_payload_real_sem_direction():
    """Payload exato do orchestrator (approve/confidence/rationale/shadow,
    round_id=0): sem direction => hit_rate indisponível, nunca inferido."""
    t = [DAY]
    led = _mk(t)
    spec = [('1', 'trend', True, True), ('2', 'trend', False, False),
            ('3', None, True, None)]
    for op, reg, won, _ in [(a, b, c, d) for a, b, c, d in spec]:
        t[0] = DAY + int(op) * 100
        snap = {'direction': 'CALL'}
        if reg:
            snap['regime'] = reg
        led.capture_decision(
            operation_id=op, scope=dict(SCOPE), snapshot=snap,
            votes=[{'agent_id': 'a1', 'approve': True, 'confidence': 0.7,
                    'rationale': 'x', 'round_id': 0, 'shadow': False},
                   {'agent_id': 'a2', 'approve': False, 'confidence': 0.6,
                    'rationale': 'y', 'round_id': 0, 'shadow': True}],
            decided_ts=t[0])
        if op != '3':
            e = led.record_verified_outcome(
                account_id='a', contract_id=1000 + int(op),
                event_kind='settlement',
                payload={'signal_id': op, 'won': won, 'epoch_close': t[0] + 60})
            led.link_operation_outcome(operation_id=op, payload={
                'won': won, 'epoch_close': t[0] + 60, 'evidence': e})
    t[0] = DAY + 1000
    consolidate_daily(led, scope=SCOPE, period_start=DAY, cutoff_ts=t[0])
    st = daily_stats_as_of(led, scope=SCOPE, period_start=DAY,
                           as_of=t[0])['stats']
    assert st['by_regime']['trend'] == {'operations': 2, 'wins': 1,
                                        'losses': 1, 'unavailable': 0}
    assert st['by_regime']['unknown']['unavailable'] == 1
    a1, a2 = st['by_agent']['a1'], st['by_agent']['a2']
    assert (a1['votes'], a1['approve'], a1['reject']) == (3, 3, 0)
    assert a1['outcomes_when_approved'] == {'wins': 1, 'losses': 1,
                                            'unavailable': 1}
    assert (a2['reject'], a2['shadow_votes']) == (3, 3)
    assert a2['outcomes_when_rejected']['wins'] == 1
    for a in (a1, a2):
        assert a['hit_rate'] is None
        assert 'hits' not in a and 'misses' not in a


def test_pacote_integra_consolidacoes_limitadas_e_point_in_time():
    from engine.agents.memory_context import MemoryContextBuilder
    t = [DAY]
    led = _mk(t)
    t[0] = DAY + 50
    led.capture_decision(operation_id='1', scope=dict(SCOPE),
                         snapshot={'direction': 'CALL', 'regime': 'trend'},
                         votes=[], decided_ts=DAY + 50)
    t[0] = DAY + 500
    consolidate_daily(led, scope=SCOPE, period_start=DAY, cutoff_ts=t[0])
    b = MemoryContextBuilder(led, cross_account=True)
    # antes de available_at: pacote não vê a consolidação
    antes = b.package(role='analyst', scope=SCOPE, decision_id='d0',
                      as_of=DAY + 400)
    assert antes['consolidations'] == []
    t[0] = DAY + 90000
    pk = b.package(role='synthesis', scope=SCOPE, decision_id='d1',
                   as_of=DAY + 90000)
    assert len(pk['consolidations']) == 1
    c = pk['consolidations'][0]
    assert c['rule'] == 'oldest_decision_per_operation_last_round'
    assert c['nature'].startswith('descriptive_counts')
    assert pk['omitted']['consolidations'] == 0
    assert 'consolidations' in pk['prompt_json']
    assert len(pk['prompt_json']) <= pk['budget_chars']
    # orçamento pequeno: consolidações caem primeiro, omissão declarada
    pk2 = b.package(role='analyst', scope=SCOPE, decision_id='d2',
                    as_of=DAY + 90000)
    assert len(pk2['prompt_json']) <= pk2['budget_chars']
    if not pk2['consolidations']:
        assert pk2['omitted']['consolidations'] == 1
    assert pk2['content_hash']


from engine.agents.memory_ledger import normalize_scope_key as _n


def _consol_rows(led, kind, period, versions):
    """Insere versões sintéticas diretas (teste de cobertura do limite)."""
    from engine.agents.memory_consolidation import _DDL, SOFTWARE_VERSION
    led.conn.executescript(_DDL)
    for v in range(1, versions + 1):
        led.conn.execute(
            "INSERT INTO memory_consolidations VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (f'{kind}-{period}-{v}', kind, _n(SCOPE) + '|acct:*', period,
             period + 86400, v, period + 100, period + 100, SOFTWARE_VERSION,
             0, f'h{v}', json.dumps({'stats': {'by_regime': {}, 'by_agent': {}}})))


def test_pacote_consolidacoes_mais_de_400_versoes_e_periodos():
    from engine.agents.memory_context import MemoryContextBuilder
    from engine.agents.memory_ledger import normalize_scope_key as _n  # noqa
    t = [DAY + 10 ** 6]
    led = _mk(t)
    _consol_rows(led, 'daily_stats', DAY + 86400, 1)
    _consol_rows(led, 'daily_stats', DAY + 2 * 86400, 401)
    b = MemoryContextBuilder(led, cross_account=True)
    cons, total = b._consolidations(_n(SCOPE), DAY + 10 ** 6)
    assert total == 2 and len(cons) == 2
    assert [c['period_start'] for c in cons] == [DAY + 2 * 86400, DAY + 86400]
    assert cons[0]['version'] == 401
    # >400 períodos: contagem exata, só o limite selecionado
    led2 = _mk(t)
    for i in range(450):
        _consol_rows(led2, 'daily_stats', DAY + i * 86400, 1)
    b2 = MemoryContextBuilder(led2, cross_account=True)
    cons2, total2 = b2._consolidations(_n(SCOPE), DAY + 500 * 86400)
    assert total2 == 450 and len(cons2) == 2
    pk = b2.package(role='synthesis', scope=SCOPE, decision_id='dz',
                    as_of=DAY + 500 * 86400)
    assert pk['omitted']['consolidations'] == 448
    rc = led2.conn.execute(
        "SELECT receipt FROM retrieval_receipts ORDER BY rowid DESC LIMIT 1"
    ).fetchone()
    assert '"eligible_periods":450' in rc[0].replace(' ', '')
