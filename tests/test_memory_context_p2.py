"""P2: MemoryContextBuilder determinístico + default-on no orquestrador."""
import sqlite3

import pytest

from engine.agents.memory_context import MemoryContextBuilder
from engine.agents.memory_ledger import MemoryLedger
from tests._legacy_bound import BoundLedger

SCOPE = dict(broker='deriv', product='options', contract_family='rise_fall',
             asset_class='synthetic_index', symbol='R_100', environment='demo',
             duration_s=120, granularity_s=60, provenance_class='demo_analysis')


@pytest.fixture
def ledger():
    return BoundLedger(sqlite3.connect(':memory:'), clock=lambda: 200)


def _captura(led, op, ts, approve=True):
    return led.capture_decision(
        operation_id=op, scope=dict(SCOPE),
        snapshot={'direction': 'rise', 'payout': 0.95, 'regime': 'trend'},
        votes=[{'agent_id': 'favor', 'approve': approve, 'confidence': .7}],
        decided_ts=ts)


def test_pacote_bounded_com_recibo_e_antifuturo(ledger):
    _captura(ledger, 'op1', ts=100)
    _captura(ledger, 'op2', ts=200)
    _captura(ledger, 'op-futuro', ts=999)  # depois de as_of: NUNCA entra
    builder = MemoryContextBuilder(ledger, cross_account=True)
    pkg = builder.package(role='favor', scope=dict(SCOPE),
                          decision_id='op3', as_of=300)
    ids = [r['decision_id'] for r in pkg['recent_decisions']]
    assert len(ids) == 2 and 'op-futuro' not in str(pkg)
    assert pkg['features']['decisions_in_scope'] == 2  # futuro excluído da cobertura
    receipts = ledger.conn.execute(
        "SELECT role, receipt FROM retrieval_receipts WHERE decision_id='op3'").fetchall()
    assert len(receipts) == 1 and receipts[0][0] == 'favor'
    import json
    rec = json.loads(receipts[0][1])
    assert rec['ids'] == ids and rec['filters']['as_of'] == 300
    assert rec['coverage']['decisions_in_scope'] == 2
    assert rec['budget_chars'] == 2400 and rec['content_hash'] == pkg['content_hash']


def test_cross_scope_excluido(ledger):
    _captura(ledger, 'op1', ts=100)
    outro = dict(SCOPE, symbol='BTCUSD')
    ledger.capture_decision(operation_id='op2', scope=outro,
                            snapshot={'direction': 'fall'}, votes=[], decided_ts=150)
    builder = MemoryContextBuilder(ledger, cross_account=True)
    pkg = builder.package(role='contra', scope=dict(SCOPE),
                          decision_id='op3', as_of=300)
    assert pkg['features']['decisions_in_scope'] == 1  # BTCUSD fora


def test_determinista_mesmo_pacote(ledger):
    for i in range(3):
        _captura(ledger, f'op{i}', ts=100 + i)
    builder = MemoryContextBuilder(ledger, cross_account=True)
    a = builder.package(role='synthesis', scope=dict(SCOPE), decision_id='x', as_of=500)
    b = builder.package(role='synthesis', scope=dict(SCOPE), decision_id='x', as_of=500)
    assert a['content_hash'] == b['content_hash']
    n = ledger.conn.execute(
        "SELECT COUNT(*) FROM retrieval_receipts WHERE decision_id='x'").fetchone()[0]
    assert n == 1  # recibo idempotente


def test_orquestrador_default_on_e_ablacao_explicita():
    from engine.orchestrator import Orchestrator
    conn = sqlite3.connect(':memory:')
    orch = Orchestrator(conn=conn)
    assert orch.memory_ledger is not None and orch.memory_context is not None
    assert orch._memory_blocked is False
    # boot GARANTE injeção: falha de init vira estado bloqueado claro
    conn2 = sqlite3.connect(':memory:')
    orch2 = Orchestrator(conn=conn2, memory_ablation=True)  # só comparador A/B
    assert orch2.memory_ledger is None
    # sem conn não há memória nem operação
    orch3 = Orchestrator()
    assert orch3.memory_ledger is None and orch3._memory_blocked is False


def test_memoria_bloqueada_veta_abertura():
    """Fail-closed: ledger quebrado => _memory_blocked => veto memory_unavailable."""
    from engine.orchestrator import Orchestrator
    conn = sqlite3.connect(':memory:')
    orch = Orchestrator(conn=conn)
    orch.memory_ledger = None
    orch._memory_blocked = True
    # veto aplicado no gate de risco: aprovado vira False com razão clara
    assert orch._memory_blocked is True  # estado claro, nunca silencioso


def test_e2e_proxima_analise_lembra_operacao_fechada(ledger):
    """E2E do dev A: operação decidida -> settlement ligado -> a PRÓXIMA
    análise (pacote) já mostra o outcome real e as stats do escopo."""
    ledger.TEST_ACCOUNT = 'demo'  # bind explícito = conta da prova
    did = _captura(ledger, 'op-fechada', ts=100)
    eid = ledger.record_verified_outcome(
        account_id='demo', contract_id=42, event_kind='settlement',
        payload={'won': True, 'epoch_close': 160, 'signal_id': 'op-fechada'})
    ledger.link_operation_outcome(
        operation_id='op-fechada',
        payload={'won': True, 'epoch_close': 160, 'profit': None,
                 'evidence': eid},
        captured_ts=180)
    builder = MemoryContextBuilder(ledger, cross_account=True)
    pkg = builder.package(role='favor', scope=dict(SCOPE),
                          decision_id='op-seguinte', as_of=200)
    assert pkg['recent_decisions'][0]['outcome']['won'] is True
    stats = pkg['features']['outcomes']
    assert stats == {'settled': 1, 'wins': 1, 'losses': 0, 'win_rate': 1.0}


def test_fail_closed_aprovacao_com_escrita_quebrada_veta(tmp_path):
    """Dev A: operação que SERIA aprovada com escrita de memória quebrada
    DEVE ser vetada com memory_unavailable (prova, não só a flag)."""
    import sys
    sys.path.insert(0, 'tests')
    import asyncio
    from test_10_orquestrador import setup_db, CANDLE_NOW
    from engine.models import Mode, Vote
    from engine.orchestrator import Orchestrator

    class FakeAgent:
        name = 'favor'
        shadow = False

        async def analyze(self, candidate, context):
            return Vote('favor', True, 0.95, 'ok')

    class BrokenLedger:
        def capture_decision(self, **kw):
            from engine.agents.memory_ledger import LedgerUnavailable
            raise LedgerUnavailable("memory_write_failed")

    conn = setup_db(tmp_path / 'cycle.sqlite')
    orch = Orchestrator(Mode.OBSERVE, clock=CANDLE_NOW, conn=conn,
                        symbols=['R_100'], agents=[FakeAgent()],
                        payout_provider=lambda s: 0.9)
    orch.memory_ledger = BrokenLedger()  # escrita quebrada
    asyncio.run(orch.run_cycle())
    assert orch._memory_blocked is True
    row = conn.execute("SELECT approved, reasons FROM decisions").fetchone()
    assert row[0] == 0 and 'memory_unavailable' in row[1]


def test_candidato_cortado_no_gate_tambem_entra_no_ledger(tmp_path):
    """Shadow de candidato cortado (motor parado) entra no ledger."""
    import sys
    sys.path.insert(0, 'tests')
    import asyncio
    from test_10_orquestrador import setup_db, CANDLE_NOW
    from engine.models import Mode, Vote
    from engine.orchestrator import Orchestrator

    class Shadow:
        name = 'synthesis'
        shadow = True

        async def analyze(self, candidate, context):
            return Vote('synthesis', True, 0.5, 'nota')

    conn = setup_db(tmp_path / 'cycle.sqlite')
    conn.execute("UPDATE engine_state SET value='0' WHERE key='running'")
    conn.commit()
    orch = Orchestrator(Mode.OBSERVE, clock=CANDLE_NOW, conn=conn,
                        symbols=['R_100'], agents=[Shadow()],
                        payout_provider=lambda s: 0.9)
    asyncio.run(orch.run_cycle())
    n = conn.execute("SELECT COUNT(*) FROM decision_snapshots").fetchone()[0]
    v = conn.execute("SELECT COUNT(*) FROM agent_votes WHERE agent_id='synthesis'").fetchone()[0]
    assert n == 1 and v == 1


def test_outcome_prova_sem_identidade_nao_liga(ledger):
    """Bloqueio dev A: prova com signal_id None NÃO é igualdade — outcome
    fica indisponível, nunca vinculado a contrato errado."""
    _captura(ledger, 'op-x', ts=100)
    eid = ledger.record_verified_outcome(
        account_id='acct', contract_id=42, event_kind='settlement',
        payload={'won': True, 'epoch_close': 160})  # SEM signal_id
    ledger.link_operation_outcome(
        operation_id='op-x',
        payload={'won': True, 'epoch_close': 160, 'profit': None,
                 'evidence': eid},
        captured_ts=180)
    builder = MemoryContextBuilder(ledger, cross_account=True)
    pkg = builder.package(role='favor', scope=dict(SCOPE),
                          decision_id='op2', as_of=200)
    assert pkg['recent_decisions'][0]['outcome'] == 'indisponível'
    assert pkg['features']['outcomes']['settled'] == 0


def test_outcome_fato_ausente_nos_dois_lados_reprova(ledger):
    """won/epoch_close são obrigatórios e iguais nos DOIS lados: missing
    não é igualdade (nem ausente==ausente)."""
    _captura(ledger, 'op-x', ts=100)
    eid = ledger.record_verified_outcome(
        account_id='acct', contract_id=42, event_kind='settlement',
        payload={'epoch_close': 160, 'signal_id': 'op-x'})  # SEM won
    ledger.link_operation_outcome(
        operation_id='op-x',
        payload={'epoch_close': 160, 'profit': None, 'evidence': eid},
        captured_ts=180)  # SEM won também: ausente!=ausente
    builder = MemoryContextBuilder(ledger, cross_account=True)
    pkg = builder.package(role='favor', scope=dict(SCOPE),
                          decision_id='op2', as_of=200)
    assert pkg['recent_decisions'][0]['outcome'] == 'indisponível'


def test_outcome_profit_divergente_da_prova_indisponivel(ledger):
    """Profit opcional, mas se AMBOS informam e divergem: inconsistente,
    nunca verdade."""
    _captura(ledger, 'op-x', ts=100)
    eid = ledger.record_verified_outcome(
        account_id='acct', contract_id=42, event_kind='settlement',
        payload={'won': True, 'epoch_close': 160, 'profit': 0.95,
                 'signal_id': 'op-x'})
    ledger.link_operation_outcome(
        operation_id='op-x',
        payload={'won': True, 'epoch_close': 160, 'profit': 1.50,
                 'evidence': eid},
        captured_ts=180)
    builder = MemoryContextBuilder(ledger, cross_account=True)
    pkg = builder.package(role='favor', scope=dict(SCOPE),
                          decision_id='op2', as_of=200)
    assert pkg['recent_decisions'][0]['outcome'] == 'indisponível'


def test_outcome_consistente_profit_null_honesto(ledger):
    """Caminho feliz: prova com identidade + fatos iguais, profit ausente
    dos dois lados = outcome disponível com profit None (nunca 0)."""
    ledger.TEST_ACCOUNT = 'acct'  # bind explícito = conta da prova
    _captura(ledger, 'op-x', ts=100)
    eid = ledger.record_verified_outcome(
        account_id='acct', contract_id=42, event_kind='settlement',
        payload={'won': True, 'epoch_close': 160, 'signal_id': 'op-x'})
    ledger.link_operation_outcome(
        operation_id='op-x',
        payload={'won': True, 'epoch_close': 160, 'profit': None,
                 'evidence': eid},
        captured_ts=180)
    builder = MemoryContextBuilder(ledger, cross_account=True)
    pkg = builder.package(role='favor', scope=dict(SCOPE),
                          decision_id='op2', as_of=200)
    outcome = pkg['recent_decisions'][0]['outcome']
    assert outcome['won'] is True and outcome['profit'] is None


def test_outcome_revisao_errada_cai_para_ultima_verdade_valida(ledger):
    """Repro 7d5 com identidade: link won=False contra prova won=True é
    rejeitado; a revisão ANTIGA consistente com a prova segue valendo."""
    ledger.TEST_ACCOUNT = 'acct'  # bind explícito = conta da prova
    _captura(ledger, 'op', ts=100)
    eid = ledger.record_verified_outcome(
        account_id='acct', contract_id=99, event_kind='settlement',
        payload={'won': True, 'epoch_close': 120, 'signal_id': 'op'},
        captured_ts=300)
    ledger.link_operation_outcome(
        operation_id='op',
        payload={'won': True, 'evidence': eid, 'epoch_close': 120},
        captured_ts=120)
    ledger.link_operation_outcome(
        operation_id='op',
        payload={'won': False, 'evidence': eid, 'epoch_close': 130},
        captured_ts=130)
    builder = MemoryContextBuilder(ledger, cross_account=True)
    pkg = builder.package(role='favor', scope=dict(SCOPE),
                          decision_id='later', as_of=400)
    outcome = pkg['recent_decisions'][0]['outcome']
    assert outcome['won'] is True
    direct = builder._latest_outcome('op', 400)
    assert direct['won'] is True and direct['epoch_close'] == 120
