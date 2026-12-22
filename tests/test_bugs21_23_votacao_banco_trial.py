"""Bugs 21-23: votacao cabe na janela do candle (timeout curto por
agente = ABSTAIN, orcamento duro por fase, decisao < 60s), banco_sujo
pos-trial limpa sozinho (aprovada DEMO recusada sem ordem nao suja) e
trial curto no update (semente do base-study fresco da producao).

Fixtures locais; nada toca rede, keyring, Deriv ou conta REAL.
"""
import asyncio
import json
import sqlite3
import time
from pathlib import Path

import scripts.aceite_1_live_demo as runner
from engine.agents.llm import FakeLlmClient
from engine.agents.team import build_team
from engine.orchestrator import Orchestrator
from scripts.check_ensaio1_live_demo import main as checker_main
from scripts.gerar_evidencia_dry_instalado import (
    comando_controlador, seed_base_study_fresco)

SCHEMA = Path(__file__).resolve().parents[1] / 'engine' / 'storage' \
    / 'schema.sql'
COMMIT = 'a' * 40


def _scope():
    return dict(broker='deriv', asset_class='forex', product='options',
                contract_family='rise_fall', environment='demo',
                symbol='frxEURUSD', duration_s=900, decision_id='d1',
                signal_id='s1', horizon_id='h0',
                evidence_asof_ms=1795400000000, weight_version='fixed1',
                config_version='c1', memory_version='off')


def _orch_pendurado(chamados):
    team = build_team(FakeLlmClient(
        '{"direction":"CALL","confidence":0.7,"rationale":"fixture"}'),
        'fake', profile='forex_v1', directional_enabled=True,
        numeric_directional_enabled=True)

    async def _pendura(candidate, ctx):
        chamados.append(1)
        await asyncio.sleep(30)

    for agente in team:
        agente.analyze_direction = _pendura
        # Sem memoria: o agente e chamado de verdade (com memoria
        # ligada e sem contexto ele nem roda, por desenho).
        agente.memory_enabled = False
    return Orchestrator(agents=team)


def _coleta(orch, **kw):
    contexts = {a.name: {} for a in orch.agents}

    async def go():
        return await orch.collect_forex_votes(
            None, trusted_scope=_scope(),
            eligible_symbols=frozenset({'frxEURUSD'}),
            contexts=contexts, parallel_specialists=True,
            parallel_concurrency=8, parallel_favor_contra=True, **kw)

    loop = asyncio.get_event_loop_policy().new_event_loop()
    try:
        return loop.run_until_complete(go())
    finally:
        loop.close()


def test_bug21_orcamento_fase_corta_agente_pendurado_com_abstain():
    # Agente pendurado com timeout de 5s, mas budget de fase pequeno:
    # a fase capa o agente e a coleta inteira fecha na soma dos
    # budgets (escala 0,3+0,2+0,2), nao em 3x o timeout do agente.
    chamados = []
    orch = _orch_pendurado(chamados)
    t0 = time.monotonic()
    col = _coleta(
        orch, agent_timeout_s=5.0,
        phase_deadline_mono=t0 + 10.0,
        phase_budget_s={'especialistas': 0.3, 'sintese': 0.2,
                        'favor_contra': 0.2})
    decorrido = time.monotonic() - t0
    assert decorrido < 1.5
    assert col['records']
    assert all(r['reason_code'] == 'collect_timeout'
               for r in col['records'].values())
    assert all(r['action'] is None for r in col['records'].values())


def test_bug21_fase_vencida_abstain_sem_chamar_agente():
    # Deadline vencido OU janela menor que o budget da fase
    # (18 > 10 restantes): nenhuma fase comeca, agente nunca
    # chamado nao conta presenca no quorum ('missing', nao
    # collect_timeout - presenca so de quem rodou e estourou).
    for prazo in (-1.0, 10.0):
        chamados = []
        orch = _orch_pendurado(chamados)
        t0 = time.monotonic()
        col = _coleta(
            orch, agent_timeout_s=5.0,
            phase_deadline_mono=t0 + prazo,
            phase_budget_s={'especialistas': 18, 'sintese': 12,
                            'favor_contra': 12})
        assert time.monotonic() - t0 < 1.0
        assert chamados == []
        assert col['records'] == {}
        assert all(e.status == 'unavailable'
                   and e.reason_code == 'missing'
                   for e in col['envelope'].agents)


def test_bug21_gate_e_o_budget_fase_viavel_nao_e_pulada():
    # Regressao shard: janela restante (0,35) maior que o budget
    # dos especialistas (0,3) mas menor que um gate estimado
    # inflado: especialistas COMECAM e sao cortados no budget
    # (ABSTAIN collect_timeout); sintese nao cabe mais (0,3+0,2 >
    # 0,35) e fica missing, sem afrouxar o teto cumulativo.
    chamados = []
    orch = _orch_pendurado(chamados)
    t0 = time.monotonic()
    col = _coleta(
        orch, agent_timeout_s=5.0,
        phase_deadline_mono=t0 + 0.35,
        phase_budget_s={'especialistas': 0.3, 'sintese': 0.2,
                        'favor_contra': 0.2})
    assert time.monotonic() - t0 < 1.5
    assert chamados  # especialistas rodaram de verdade
    assert col['records']
    assert all(r['reason_code'] == 'collect_timeout'
               for r in col['records'].values())
    assert col['phase_skipped'] == 'sintese'
    por_id = {e.id: e for e in col['envelope'].agents}
    assert por_id['synthesis'].reason_code == 'missing'
    assert por_id['favor'].reason_code == 'missing'


def test_bug21_constantes_decisao_abaixo_de_60s():
    assert runner.TIMEOUT_AGENTE_CURTO_S == 12.0
    assert sum(runner.ORCAMENTO_FASES_VOTACAO_S.values()) == 42
    assert runner.TETO_COLETA_VOTACAO_S == 50.0
    assert sum(runner.ORCAMENTO_FASES_VOTACAO_S.values()) \
        < runner.TETO_COLETA_VOTACAO_S < 60
    # Sem gate estimado separado maior que o budget (legado
    # 25/15/15 pulava fase viavel e esvaziava a coleta): o gate
    # de inicio E o budget duro, por construcao no orquestrador.
    assert not hasattr(runner, 'GATE_FASES_VOTACAO_S')
    assert runner._mapa_timeout_coleta({}) == 12.0


def _banco_trial(tmp_path, *, conta='DEMO', ordem=False,
                 intent_state=None, contract_id=None):
    tmp_path.mkdir(parents=True, exist_ok=True)
    db = tmp_path / 'run.sqlite'
    conn = sqlite3.connect(db)
    conn.executescript(SCHEMA.read_text(encoding='utf-8'))
    conn.executescript(
        'CREATE TABLE order_intents ('
        'idempotency_key TEXT PRIMARY KEY, scope TEXT NOT NULL,'
        ' decision_id INTEGER NOT NULL, proposal_id TEXT NOT NULL,'
        ' ask_price REAL NOT NULL, created_ms INTEGER NOT NULL,'
        " state TEXT NOT NULL CHECK (state IN ('intent','unknown',"
        " 'bought_unrecorded','bought','settled','resolved_no_buy')),"
        ' contract_id INTEGER, order_id INTEGER, settle_profit TEXT,'
        ' settle_status TEXT, settle_epoch INTEGER, settle_digest TEXT);'
        'CREATE TABLE forex_demo_terminal_outbox ('
        ' intent_key TEXT PRIMARY KEY, contract_id INTEGER NOT NULL UNIQUE,'
        ' settlement_digest TEXT NOT NULL, payload TEXT NOT NULL);')
    conn.execute("INSERT INTO signals(symbol,epoch,regime,indicators) "
                 "VALUES('frxEURUSD',1000,'r','{}')")
    conn.execute(
        'INSERT INTO decisions(signal_id,direction,payout,duration_s,'
        "approved,stake,reasons,conta) VALUES(1,'CALL',1.75,900,1,1,"
        "'[]',?)", (conta,))
    if ordem:
        conn.execute(
            'INSERT INTO orders(decision_id,contract_id,buy_price,'
            "epoch_open,duration_s,status) VALUES(1,42,1.0,1000,900,"
            "'won')")
    if intent_state is not None:
        conn.execute(
            "INSERT INTO order_intents VALUES('k1','escopo',1,'p',1.0,"
            '1000000,?,?,NULL,NULL,NULL,NULL,NULL)',
            (intent_state, contract_id))
    conn.commit()
    conn.close()
    return db


def test_bug22_aprovada_demo_recusada_sem_ordem_nao_suja(tmp_path):
    # Sem intent (recusada antes da reserva) e com reserva resolvida
    # sem compra: audit-empty limpo, relancamento segue sozinho.
    for nome, kw in (('sem_intent', {}),
                     ('resolvida', {'intent_state': 'resolved_no_buy'})):
        db = _banco_trial(tmp_path / nome, **kw)
        assert checker_main(['--audit-empty', '--db-path', str(db)]) == 0


def test_bug22_sujo_de_verdade_segue_bloqueando(tmp_path):
    casos = (
        ('real', {'conta': 'REAL'}),
        ('com_ordem', {'ordem': True}),
        ('pendente', {'intent_state': 'intent'}),
        ('desconhecido', {'intent_state': 'unknown'}),
        ('com_contrato', {'intent_state': 'resolved_no_buy',
                          'contract_id': 42}),
    )
    for nome, kw in casos:
        db = _banco_trial(tmp_path / nome, **kw)
        assert checker_main(['--audit-empty', '--db-path', str(db)]) == 1, nome


def _base_study(tmp_path, datas):
    base = tmp_path / 'work' / 'base-study'
    base.mkdir(parents=True)
    for nome, dia in datas.items():
        (base / nome).write_text(
            json.dumps({'date': dia, 'study': {'x': 1}}),
            encoding='utf-8')
    return tmp_path


def test_bug23_seed_so_com_cache_fresco_do_dia(tmp_path):
    fresco = _base_study(tmp_path / 'fresco',
                         {'frxEURUSD.json': 'DIA-ATUAL',
                          'frxGBPUSD.json': 'DIA-ATUAL'})
    assert seed_base_study_fresco(fresco, hoje='DIA-ATUAL') \
        == fresco / 'work'
    cmd = comando_controlador(fresco, fresco / 'out', COMMIT,
                              seed_dir=fresco / 'work')
    assert '-SeedBaseStudyDir' in cmd[-1]

    velho = _base_study(tmp_path / 'velho',
                        {'frxEURUSD.json': 'DIA-ANTERIOR'})
    assert seed_base_study_fresco(velho, hoje='DIA-ATUAL') is None
    misto = _base_study(tmp_path / 'misto',
                        {'frxEURUSD.json': 'DIA-ATUAL',
                         'frxGBPUSD.json': 'DIA-ANTERIOR'})
    assert seed_base_study_fresco(misto, hoje='DIA-ATUAL') is None
    assert seed_base_study_fresco(tmp_path / 'ausente',
                                  hoje='DIA-ATUAL') is None
    cmd_sem = comando_controlador(velho, velho / 'out', COMMIT)
    assert '-SeedBaseStudyDir' not in cmd_sem[-1]
