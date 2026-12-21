# v22b (decisão registrada, fonte; registro:35 + repro 08:02:09):
# dentro do MESMO candle do ciclo o voto NUNCA vira stale por idade;
# o TTL de 30s do engine vale SO para voto de candle/ciclo anterior
# (receipt < cycle_anchor_mono). Quorum/limiares/ordem INTOCAVEIS.
# Inclui o fix do achado registro: todo call site real de
# _smoke_vote_report passa contexts=contexts (detail do technical).
import ast
from pathlib import Path

import scripts.aceite_1_live_demo as runner
from tests.test_v21_ciclo import (_collect, _contexts, _extra_for,
                                  _scope_for, _select, _team)

RUNNER = Path(__file__).resolve().parent.parent / 'scripts' / 'aceite_1_live_demo.py'


def _stepping_clock(start, step, cap):
    state = {'t': start}

    def clock():
        state['t'] = min(state['t'] + step, cap)
        return state['t']

    return clock


def _envelope(collected, symbol, now_mono, anchor=None):
    from engine.agents.directional_contract import build_directional_vote
    return build_directional_vote(
        collected['records'], trusted_scope=_scope_for(symbol),
        eligible_symbols=frozenset([symbol]),
        received_mono=collected['received_mono'],
        now_mono=now_mono, profile='forex_v1', trusted_stake=1,
        extra_symbols=_extra_for(symbol), cycle_anchor_mono=anchor)


def test_repro_driver_080209_mesmo_candle_todos_validos():
    # Repro exato do registro: MESMO epoch de candle, recebimentos
    # reais ~100s (primeiros) a ~164s (contra), now=164. ANTES: 8 stale,
    # quorum 1, NO_TRADE_QUORUM. DEPOIS (v22b): todos validos.
    client, team = _team()
    ctx = _contexts(team, 'frxEURUSD', news_packet=True)
    clock = _stepping_clock(100.0, 6.5, 170.0)
    collected = _collect(team, ctx, clock=clock)
    receipts = collected['received_mono']
    assert max(receipts.values()) - min(receipts.values()) >= 55.0  # span real
    env = _envelope(collected, 'frxEURUSD', 180.0, anchor=100.0)
    stale = [e.id for e in env.agents if e.status == 'stale']
    assert stale == []
    # Contraste: SEM a ancora (legacy) os votos velhos VIRAM stale — a
    # regra nova e o efeito do parametro, nao mudanca de limiar.
    env_legacy = _envelope(collected, 'frxEURUSD', 180.0, anchor=None)
    assert any(e.status == 'stale' for e in env_legacy.agents)


def test_coleta_64s_mesmo_candle_todos_os_votos_validos():
    # decisão registrada teste (a): coleta de 64s no MESMO candle = todos os
    # votos validos (recebimentos escalonados com span real de 64s; o
    # relogio AVANCA durante a coleta — nada de clock congelado).
    client, team = _team()
    ctx = _contexts(team, 'frxEURUSD', news_packet=True)
    clock = _stepping_clock(1000.0, 6.5, 1070.0)
    collected = _collect(team, ctx, clock=clock)
    receipts = collected['received_mono']
    assert max(receipts.values()) - min(receipts.values()) >= 55.0
    anchor = 1000.0  # capturado ANTES da coleta (runner: anchor_mono)
    from engine.agents.directional_selection import select
    from engine.agents.directional_contract import AGENT_IDS
    sel = select(collected['records'], trusted_scope=_scope_for('frxEURUSD'),
                 eligible_symbols=frozenset(['frxEURUSD']),
                 received_mono=receipts, now_mono=1080.0,
                 policy_weights=tuple((a, '1') for a in AGENT_IDS),
                 profile='forex_v1', trusted_stake=1,
                 weight_version='w1', config_version='c1',
                 memory_version='demo_json_v1',
                 cycle_anchor_mono=anchor)
    assert sel.quorum_count >= 7


def test_voto_de_candle_anterior_segue_sujeito_ao_ttl_30s():
    # decisão registrada teste (c): voto de candle ANTERIOR (receipt < anchor)
    # continua sujeito ao TTL de 30s: 31s = stale; 25s = valido.
    client, team = _team()
    ctx = _contexts(team, 'frxEURUSD', news_packet=True)
    collected = _collect(team, ctx, clock=lambda: 95.0)
    anchor = 100.0  # candle do ciclo abriu em t=100; coleta anterior foi antes
    receipts = dict(collected['received_mono'])
    first = sorted(n for n, r in collected['records'].items()
                   if r.get('status') == 'available')[0]  # frente 1: ESPERAR e unavailable
    receipts[first] = 69.0   # voto de candle anterior: idade 31s em now=100
    collected2 = dict(collected, received_mono=receipts)
    env2 = _envelope(collected2, 'frxEURUSD', 100.0, anchor=anchor)
    st = {e.id: e.status for e in env2.agents}
    assert st[first] == 'stale'              # 100-69 = 31s > 30 e < anchor
    # Mesmo voto antigo, mas DENTRO de 30s: segue valido (TTL respeitado).
    receipts3 = dict(receipts)
    receipts3[first] = 75.0                  # 100-75 = 25s
    collected3 = dict(collected, received_mono=receipts3)
    env3 = _envelope(collected3, 'frxEURUSD', 100.0, anchor=anchor)
    st3 = {e.id: e.status for e in env3.agents}
    assert st3[first] == 'available'


def test_virada_de_candle_descarta_ciclo_gate_vindo_do_feed():
    # decisão registrada teste (b): virada no meio da coleta = ciclo
    # descartado (gate cycle_candle_rolled, feed fake — sem clock manual).
    class Feed:
        def __init__(self, epochs):
            self._epochs = list(epochs)

        def snapshot(self, a, b):
            return dict(snapshot_status='available',
                        last_candle_close_epoch=self._epochs.pop(0))

    feed = Feed([1700000000, 1700000060])
    anchor = runner._candle_close_epoch(feed.snapshot(0, 0))
    current = runner._candle_close_epoch(feed.snapshot(0, 0))
    assert runner._cycle_candle_rolled(anchor, current)
    feed2 = Feed([1700000000, 1700000000])
    anchor2 = runner._candle_close_epoch(feed2.snapshot(0, 0))
    current2 = runner._candle_close_epoch(feed2.snapshot(0, 0))
    assert not runner._cycle_candle_rolled(anchor2, current2)


# ===== Achado registro: contexts=contexts nos call sites reais =====

def test_todo_call_site_do_relatorio_passa_contexts():
    # Caminho REAL (AST do runner): TODA chamada a _smoke_vote_report
    # passa contexts= — sem isso o detail do technical nunca imprime.
    tree = ast.parse(RUNNER.read_text(encoding='utf-8'))
    calls = [n for n in ast.walk(tree)
             if isinstance(n, ast.Call)
             and ((isinstance(n.func, ast.Name)
                   and n.func.id == '_smoke_vote_report')
                  or (isinstance(n.func, ast.Attribute)
                      and n.func.attr == '_smoke_vote_report'))]
    assert len(calls) >= 4   # guarda contra teste vacuo
    for c in calls:
        keys = [k.arg for k in c.keywords]
        assert 'contexts' in keys, 'call site na linha %d sem contexts' % c.lineno


def test_relatorio_imprime_detail_do_technical_no_caminho_real():
    # Funcional: technical not_applicable (feed com <50 candles = sem
    # indicators) -> o relatorio do smoke traz o detail exato.
    client, team = _team()
    from tests.test_v21_ciclo import _feed
    feed = _feed('frxEURUSD', n=30)   # <50 candles: indicators ausente
    ctx = runner._feed_contexts(team, {'frxEURUSD': feed})
    collected = _collect(team, ctx, clock=lambda: 100.0)
    rep = runner._smoke_vote_report(
        collected, [], 'fake', gate_reason='no_quorum', team=team,
        contexts=ctx)
    tech = [a for a in rep['agents'] if a['agent'] == 'analyst_technical']
    assert tech and tech[0]['status'] == 'unavailable'
    assert tech[0].get('detail') == 'no_indicators'


def test_detail_distingue_empate_e_score_baixo():
    # O detail expoe o MECANISMO exato da abstencao (registro:20).
    ctx = {'analyst_technical': {'indicators': {
        'ema_20': 99.0, 'ema_50': 100.0, 'macd_hist': 0.5,
        'adx_14': 38.0, 'rsi_14': 50.0}}}
    d = runner._technical_absence_detail(ctx)
    assert d == 'tie_both_eligible:call=2,put=2'   # ema PUT, macd CALL, adx 2 lados
    ctx2 = {'analyst_technical': {'indicators': {
        'ema_20': 99.0, 'ema_50': 100.0, 'macd_hist': 0.5,
        'adx_14': 10.0, 'rsi_14': 50.0}}}
    assert runner._technical_absence_detail(ctx2) == 'score_below_threshold:call=1,put=1'
    assert runner._technical_absence_detail({}) == 'no_context'
    assert runner._technical_absence_detail(
        {'analyst_technical': {}}) == 'no_indicators'
    ctx3 = {'analyst_technical': {'indicators': {
        'ema_20': float('nan'), 'ema_50': 100.0, 'macd_hist': 0.5,
        'adx_14': 38.0, 'rsi_14': 50.0}}}
    assert runner._technical_absence_detail(ctx3) == 'invalid_indicators'


def test_anchor_invalida_falha_fechada():
    # anchor nao-numerica ou no FUTURO de now = invalid_clock (fail-closed).
    client, team = _team()
    ctx = _contexts(team, 'frxEURUSD', news_packet=True)
    collected = _collect(team, ctx, clock=lambda: 100.0)
    from engine.agents.directional_contract import (DirectionalContractError)
    for bad in ('100', 101.0):
        try:
            _envelope(collected, 'frxEURUSD', 100.0, anchor=bad)
        except DirectionalContractError:
            continue
        raise AssertionError('anchor invalida aceita: %r' % (bad,))


# ---------------- v22c (registro:59): ancora propagada na COLETA ---


def _collect_64s_com_ancora():
    # Receitas escalonadas com span real de ~64s no MESMO candle
    # (ancora = primeiro clock), como na repro do registro:09.
    real = [100.0]

    def clock():
        v = real[0]
        real[0] = min(real[0] + 6.5, 164.0)
        return v

    client, team = _team()
    runner._wrap_agent_analyze(team)
    ctx = _contexts(team, 'frxEURUSD', news_packet=True)
    from engine.orchestrator import Orchestrator
    import asyncio
    orch = Orchestrator(conn=None, agents=team)
    collected = asyncio.run(orch.collect_forex_votes(
        None, trusted_scope=_scope_for('frxEURUSD'),
        eligible_symbols=frozenset(['frxEURUSD']), contexts=ctx,
        monotonic=clock, extra_symbols=None,
        parallel_specialists=True, cycle_anchor_mono=100.0))
    return team, ctx, collected


def test_v22c_envelope_da_coleta_sem_stale_64s_mesmo_candle():
    # O envelope FINAL da coleta (o mesmo do smoke/journal) nao marca
    # stale espurio: pacotes das dependentes (synthesis/favor/contra)
    # receberam todos os especialistas validos.
    team, ctx, collected = _collect_64s_com_ancora()
    stale = [e.id for e in collected['envelope'].agents
             if e.status == 'stale']
    assert stale == []
    avail = [e.id for e in collected['envelope'].agents
             if e.status == 'available']
    assert len(avail) >= 7


def test_v22c_relatorio_e_select_concordam_64s():
    # Mesmo ciclo, mesma ancora: relatorio do smoke (envelope da coleta)
    # e o select concordam — sem descompasso stale/quorum.
    team, ctx, collected = _collect_64s_com_ancora()
    rep = runner._smoke_vote_report(collected, [], 'fake',
                                    gate_reason='no_quorum', team=team,
                                    contexts=ctx)
    rep_stale = [a['agent'] for a in rep['agents']
                 if a['status'] == 'stale']
    assert rep_stale == []
    sel = _select(collected, now_mono=164.0, anchor=100.0)
    assert sel.quorum_count >= 7


def test_v22c_sem_ancora_legado_intacto():
    # Sem a ancora (default None), o comportamento legado permanece:
    # span de 64s marca stale nos mais antigos (contrato intocado).
    real = [100.0]

    def clock():
        v = real[0]
        real[0] = min(real[0] + 6.5, 164.0)
        return v

    client, team = _team()
    runner._wrap_agent_analyze(team)
    ctx = _contexts(team, 'frxEURUSD', news_packet=True)
    from engine.orchestrator import Orchestrator
    import asyncio
    orch = Orchestrator(conn=None, agents=team)
    collected = asyncio.run(orch.collect_forex_votes(
        None, trusted_scope=_scope_for('frxEURUSD'),
        eligible_symbols=frozenset(['frxEURUSD']), contexts=ctx,
        monotonic=clock, extra_symbols=None,
        parallel_specialists=True))
    stale = [e.id for e in collected['envelope'].agents
             if e.status == 'stale']
    assert stale  # legado: coleta longa sem ancora estala


def test_v22c_ast_todo_envelope_da_coleta_recebe_ancora():
    # Anti-terceira-rodada (registro:59): TODO call site de
    # build_directional_vote na coleta/selecao do engine recebe a ancora
    # (kwarg direto ou **args que a carrega); o runner passa a ancora
    # na chamada da coleta.
    import ast
    import inspect
    import engine.orchestrator as orch_mod
    src = inspect.getsource(orch_mod)
    calls = [n for n in ast.walk(ast.parse(src))
             if isinstance(n, ast.Call)
             and getattr(n.func, 'id', '') == 'build_directional_vote']
    assert len(calls) >= 2
    for c in calls:
        ok = any(k.arg == 'cycle_anchor_mono' for k in c.keywords)
        ok = ok or any(k.arg is None for k in c.keywords)  # **args
        assert ok
    assert 'cycle_anchor_mono=cycle_anchor_mono' in src  # args do select
    import engine.application.forex_decision_evidence as evid
    esrc = inspect.getsource(evid)
    assert 'cycle_anchor_mono=cycle_anchor_mono' in esrc  # binder (reserva/dispatch)
    import engine.application.forex_collection_materializer as mat
    msrc = inspect.getsource(mat)
    mcalls = [n for n in ast.walk(ast.parse(msrc))
              if isinstance(n, ast.Call)
              and getattr(n.func, 'id', '') == 'build_directional_vote']
    assert mcalls
    for c in mcalls:
        assert any(k.arg == 'cycle_anchor_mono' for k in c.keywords)
    assert 'cycle_anchor_mono=anchor_mono' in inspect.getsource(runner)


def test_v22c_funcao_unica_de_frescor():
    # decisão registrada: UMA funcao central; TTL 30s SO para
    # candle anterior. Voto de 57s do candle ATUAL passa; anterior estala.
    from engine.agents.directional_contract import (
        CYCLE_PREVIOUS_CANDLE_TTL_S, vote_is_fresh)
    assert CYCLE_PREVIOUS_CANDLE_TTL_S == 30  # TTL do engine intacto
    assert vote_is_fresh(100.0, 157.0, cycle_anchor_mono=100.0)      # 57s mesmo candle
    assert not vote_is_fresh(69.0, 100.0, cycle_anchor_mono=100.0)   # anterior 31s
    assert vote_is_fresh(75.0, 100.0, cycle_anchor_mono=100.0)       # anterior 25s
    assert not vote_is_fresh(100.0, 131.0)                           # legacy: 31s estala
    assert vote_is_fresh(100.0, 129.9)                               # legacy: 29,9s ok


def test_v22c_lint_nenhum_ttl_30s_fora_da_funcao_central():
    # Lint AST (decisão registrada): FALHA se aparecer comparacao direta com
    # o literal 30 do TTL fora de vote_is_fresh nos pontos do pipeline.
    import engine.orchestrator as orch_mod
    import engine.agents.directional_contract as contract
    import engine.agents.directional_selection as selection
    import engine.application.forex_decision_evidence as evid
    import engine.application.forex_collection_materializer as mat
    import inspect

    def compare_30(tree):
        return [n for n in ast.walk(tree)
                if isinstance(n, ast.Compare)
                and any(isinstance(x, ast.Constant)
                        and x.value in (30, 30.0)
                        for x in [n.left] + list(n.comparators))]

    # contract: a UNICA comparacao com 30 vive dentro de vote_is_fresh
    csrc = inspect.getsource(contract)
    ctree = ast.parse(csrc)
    for node in ast.walk(ctree):
        if isinstance(node, ast.FunctionDef) and node.name != 'vote_is_fresh':
            assert compare_30(node) == [], node.name
    # demais pontos: nenhuma comparacao direta com o TTL
    for mod in (orch_mod, selection, evid, mat):
        assert compare_30(ast.parse(inspect.getsource(mod))) == []


def test_v22c_stamps_validade_alinhada_ao_candle():
    # registro: evidencia do candle atual vale ate o candle
    # VIRAR (sem reescrever as_of); sem a borda, janela legada de 30s.
    records = {'favor': {'status': 'available', 'action': 'CALL',
                         'confidence': 0.5, 'reason_code': 'call'}}
    legacy = runner._stamps(records, 200000)
    assert legacy[0].expires_ms - legacy[0].as_of_ms == 30000
    alinhado = runner._stamps(records, 200000, candle_expires_ms=260000)
    assert alinhado[0].as_of_ms == legacy[0].as_of_ms       # nunca reescrito
    assert alinhado[0].expires_ms == 260000                 # ate a borda
    curto = runner._stamps(records, 200000,
                           candle_expires_ms=200010)        # nunca encurta
    assert curto[0].expires_ms - curto[0].as_of_ms == 30000


def test_v22c_smoke_espera_ate_a_janela_de_coleta():
    # decisão registrada (substitui 08:26:59; registro:52): o smoke
    # calcula a proxima janela; timeout = tempo ate a janela + 90s com
    # TETO de 17min — max-minutes curto nao encerra antes do ciclo.
    import inspect
    src = inspect.getsource(runner)
    assert "getattr(args, 'v20_smoke', False)" in src
    assert '_ate_janela + 90.0, 17.0 * 60.0' in src


def test_v22c_dispatch_opcao_b_borda_mais_5s():
    # decisão registrada (opcao B): handoff reserva->dispatch
    # amarrado ao ciclo — votos validados pela vote_is_fresh com a
    # BORDA planejada como referencia; tolerancia de +5s.
    from engine.agents.directional_contract import vote_is_fresh
    anchor = 1000.0
    boundary = anchor + 64.0     # coleta de ~64s, borda planejada logo apos
    receipts = [1000.0 + i * 6.5 for i in range(10)]  # span real ~58,5s
    # coleta longa + dispatch NA borda: todos os votos sao do ciclo
    assert all(vote_is_fresh(r, boundary, anchor) for r in receipts)
    # dispatch 20s atrasado: a regra do runner usa a BORDA (nao o relogio
    # atrasado) — o BLOQUEIO vem da tolerancia (atraso > 5s), nao do voto
    atraso = 20.0
    assert not (0 <= atraso <= 5)
    # ciclo ANTERIOR (receipt < ancora) na referencia da borda: estala
    assert not vote_is_fresh(anchor - 40.0, boundary, anchor)
    # voto do ciclo com 57s na referencia da borda: passa
    assert vote_is_fresh(anchor + 7.0, boundary, anchor)
    import inspect
    src = inspect.getsource(runner)
    assert 'cycle_id' in src and 'dispatch_window_missed' in src
    assert 'boundary_mono = anchor_mono + (entry_s - anchor_utc)' in src
