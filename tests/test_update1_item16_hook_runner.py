"""Testes TDD para hook item16 no runner - rodada 1 de 4."""
import asyncio
import json
import os
import sqlite3
import time
from pathlib import Path
from unittest.mock import MagicMock, AsyncMock

import pytest

import scripts.aceite_1_live_demo as runner


@pytest.fixture
def shared_db_fixture(tmp_path):
    """Fixture compartilhada para setup do banco com schema."""
    db_path = tmp_path / 'test.sqlite'
    conn = sqlite3.connect(db_path)
    
    # Criar schema principal
    schema_sql = Path(runner.__file__).resolve().parents[1] / 'engine' / 'storage' / 'schema.sql'
    conn.executescript(schema_sql.read_text(encoding='utf-8'))
    
    # Instalar schema de intents
    from engine.execution.executor import install_intent_schema
    install_intent_schema(conn)
    
    # Pre-popular estado 'bought' para frxEURUSD CALL
    # Criar um signal primeiro
    conn.execute("""
        INSERT INTO signals (symbol, epoch, regime, indicators, conta)
        VALUES ('frxEURUSD', 1000770, 'test', '{}', 'DEMO')
    """)
    signal_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    
    # Criar uma decisão com state 'bought'
    conn.execute("""
        INSERT INTO decisions (signal_id, direction, payout, duration_s, approved, stake, reasons, conta)
        VALUES (?, 'CALL', 1.0, 900, 1, 1.0, '[]', 'DEMO')
    """, (signal_id,))
    decision_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    
    # (A) Inserir ORDER_INTENT com state 'bought' ligado a essa decision
    conn.execute("""
        INSERT INTO order_intents (idempotency_key, scope, decision_id, proposal_id, ask_price, created_ms, state)
        VALUES ('test-intent', 'DEMO/demo', ?, 'test-proposal', 1.0, ?, 'bought')
    """, (decision_id, int(time.time() * 1000)))
    
    conn.commit()
    conn.close()
    
    return db_path


class FakeLlm:
    def __init__(self, fail=False):
        self.fail = fail
        self.calls = 0

    async def complete(self, system, user, model):
        self.calls += 1
        if self.fail:
            raise RuntimeError('llm down')
        return '{"direction":"CALL","confidence":0.9,"rationale":"fixture"}'


class FakeSession:
    def __init__(self, verified=True):
        self.verified = verified
        self.closed = False

    async def connect_and_verify(self):
        if not self.verified:
            raise runner.DemoReadOnlyError()
        return dict(environment='demo', currency='USD', verified=True, can_buy=False)

    async def balance(self):
        return dict(environment='demo', currency='USD', balance='10000', can_buy=False)

    async def proposal(self, *, symbol, direction):
        return dict(environment='demo', symbol=symbol, direction=direction,
                    ask_price='1', payout='1.9', duration_s=900, can_buy=False)

    def stop(self):
        pass

    async def close(self):
        self.closed = True


class FakeFeed:
    def snapshot(self, now_epoch, now_mono):
        return dict(snapshot_status='unavailable', candle_batch=None,
                    tick_age_s=None, candle_age_s=None)


async def fake_pump(feeds, stop_flag):
    while not stop_flag['stop']:
        await asyncio.sleep(0.05)


def fake_calendar():
    class C:
        async def refresh(self):
            pass

        def get(self):
            return None
    return C()


def base_args(tmp_path, extra=()):
    return ['--aceite1-live-demo', '--service', 'svc', '--username', 'usr',
            '--pin', 'DOTFIXTURE', '--llm-service', 'lsvc', '--llm-username', 'lusr',
            '--db-path', str(tmp_path / 'test.sqlite'), '--work-root', str(tmp_path / 'work'),
            '--max-minutes', '1', *extra]


def factories(session=None, llm=None):
    return dict(session_factory=lambda args: session or FakeSession(),
                llm_factory=lambda args: llm or FakeLlm(),
                calendar_factory=fake_calendar, sleep=asyncio.sleep,
                feed_pump=fake_pump, feeds_factory=lambda: {s: FakeFeed() for s in runner.PAIRS})


# (B) RELOGIO FAKE (OBRIGATORIO)
clock = {'t': 1000770.0}


async def fake_sleep(d):
    """Fake sleep que avança o relógio."""
    clock['t'] += max(d, .001)
    await asyncio.sleep(0)


async def test_runner_recusa_quando_funcao_nega(shared_db_fixture, tmp_path, capsys):
    """Teste 1: runner recusa compra quando flag de exposição de moeda está ativa."""
    # Setup com flag de exposição de moeda ativa
    os.environ['ODT_FLAG_EXPOSICAO_MOEDA'] = '1'
    
    # Injetar decisão/signal para frxGBPUSD CALL (conflita com frxEURUSD CALL existente)
    conn = sqlite3.connect(shared_db_fixture)
    
    # Criar signal para frxGBPUSD CALL
    conn.execute("""
        INSERT INTO signals (symbol, epoch, regime, indicators, conta)
        VALUES ('frxGBPUSD', 1000771, 'test', '{}', 'DEMO')
    """)
    signal_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    
    # Criar decisão para frxGBPUSD CALL
    conn.execute("""
        INSERT INTO decisions (signal_id, direction, payout, duration_s, approved, stake, reasons, conta)
        VALUES (?, 'CALL', 1.0, 900, 1, 1.0, '[]', 'DEMO')
    """, (signal_id,))
    conn.commit()
    conn.close()
    
    # Configurar relogio fake e factories
    kw = factories()
    kw.update(sleep=fake_sleep, utc=lambda: clock['t'], monotonic=lambda: clock['t'], now_ms=lambda: int(clock['t'] * 1000))
    
    # Executar runner com frxGBPUSD CALL (conflito de moeda com frxEURUSD CALL existente)
    args = base_args(tmp_path, ['--symbols', 'frxGBPUSD'])
    
    # Técnica: injetar decision/signal no sqlite e usar feed custom mínimo
    # (evita chamadas reais ao broker quando harness não suporta compra)
    
    rc = await runner.run(argv=args, **kw)
    
    # Verificar saída JSON
    captured = capsys.readouterr()
    output_lines = captured.out.strip().split('\n')
    
    # Encontrar linha final com orders_sent
    orders_sent = None
    for line in output_lines:
        if line.strip():
            try:
                data = json.loads(line)
                if 'orders_sent' in data:
                    orders_sent = data['orders_sent']
                    break
            except json.JSONDecodeError:
                continue
    
    # Asserts OBRIGATORIOS
    assert orders_sent == 0, f"orders_sent deve ser 0, mas foi {orders_sent}"
    
    # Verificar pelo menos 1 refusal com motivo 'exposicao_moeda'
    refusal_found = False
    for line in output_lines:
        if line.strip():
            try:
                data = json.loads(line)
                if data.get('type') == 'refusal' and data.get('reason') == 'exposicao_moeda':
                    refusal_found = True
                    break
            except json.JSONDecodeError:
                continue
    
    assert refusal_found, "Deve haver pelo menos 1 refusal com motivo 'exposicao_moeda'"
    
    # Verificar pelo menos 1 cycle com gate_reason 'exposicao_moeda'
    cycle_found = False
    for line in output_lines:
        if line.strip():
            try:
                data = json.loads(line)
                if data.get('type') == 'cycle' and data.get('gate_reason') == 'exposicao_moeda':
                    cycle_found = True
                    break
            except json.JSONDecodeError:
                continue
    
    assert cycle_found, "Deve haver pelo menos 1 cycle com gate_reason 'exposicao_moeda'"
    
    # Limpar flag
    del os.environ['ODT_FLAG_EXPOSICAO_MOEDA']
