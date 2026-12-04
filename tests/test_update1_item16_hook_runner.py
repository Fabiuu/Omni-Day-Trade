"""Testes TDD para hook item16 no runner - rodada 1 de 4."""
import asyncio
import importlib.util
import json
import os
import sqlite3
import time
from pathlib import Path
from unittest.mock import MagicMock, AsyncMock

import pytest

import scripts.aceite_1_live_demo as runner

_FD = Path(__file__).with_name('test_aceite1_fixes_driver.py')
_spec = importlib.util.spec_from_file_location('aceite1_fixes_harness', _FD)
fx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fx)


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


async def test_runner_recusa_quando_funcao_nega(tmp_path, monkeypatch, capsys):
    """Com flag ativa, dois ciclos reais recusam a segunda compra por moeda."""
    monkeypatch.setenv('ODT_FLAG_EXPOSICAO_MOEDA', '1')
    from engine.storage import exposicao_moeda

    chamadas = []
    verifica_original = exposicao_moeda.verifica_exposicao_moeda

    def espiao(*args, **kwargs):
        chamadas.append((args, kwargs))
        return verifica_original(*args, **kwargs)

    monkeypatch.setattr(exposicao_moeda, 'verifica_exposicao_moeda', espiao)
    E = 1000800
    E2 = E + 900
    feeds = {s: fx._BatchFeed([E - 120], last_rx=E - 33) for s in runner.PAIRS}
    rx_schedule = (E-33, E-3, E+2, E+32, E2-33, E2-3, E2+2, E2+32)
    code, buy_at, out = await fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=feeds,
        rx_schedule=rx_schedule, bar_schedule=((E2 - 33, E + 780),),
        poc_overrides={804: dict(status='open', is_sold=0),
                       805: dict(status='open', is_sold=0)},
        extra_argv=('--perfil-demo-96', '--max-minutes', '25', '--symbols',
                    'frxEURUSD,frxGBPUSD'),
        stop_at_clock=E2 + 120)

    assert code == 4 and out['status'] == 'stopped_by_owner'
    assert 'startup_drain' in out and out['startup_drain'] == []
    assert len(buy_at) == 1 and E <= buy_at[0] < E + 2
    with sqlite3.connect(tmp_path / 'a.sqlite') as conn:
        estados = dict(conn.execute(
            "SELECT s.symbol, oi.state FROM order_intents oi "
            "JOIN decisions d ON d.id=oi.decision_id "
            "JOIN signals s ON s.id=d.signal_id "
            "WHERE oi.contract_id IS NOT NULL").fetchall())
        gbp_intents = conn.execute(
            "SELECT COUNT(*) FROM order_intents oi "
            "JOIN decisions d ON d.id=oi.decision_id "
            "JOIN signals s ON s.id=d.signal_id "
            "WHERE s.symbol='frxGBPUSD'").fetchone()[0]
    assert estados == {'frxEURUSD': 'bought_unrecorded'}
    assert gbp_intents == 0

    captured = capsys.readouterr()
    output_lines = [line for line in captured.out.splitlines() if line.strip()]
    json_rows = [json.loads(line) for line in output_lines]
    assert any(row.get('type') == 'refusal' and
               row.get('reason') == 'exposicao_moeda' for row in json_rows)
    cycle_log = (tmp_path / 'work' / 'cycle-log.jsonl').read_text()
    cycle_rows = [json.loads(line) for line in cycle_log.splitlines() if line.strip()]
    assert any(row.get('gate_reason') == 'exposicao_moeda' and
               row.get('symbol') == 'frxGBPUSD' for row in cycle_rows)
    assert len(chamadas) == 2
    assert sum(1 for args, kwargs in chamadas if 'frxGBPUSD' in args or
               'frxGBPUSD' in kwargs.values()) == 1
    assert all('USD' in repr((args, kwargs)) for args, kwargs in chamadas)


@pytest.mark.asyncio
async def test_runner_flag_off_comportamento_inalterado(tmp_path, monkeypatch, capsys):
    """Com flag ausente, dois ciclos reais compram sem consultar o hook."""
    monkeypatch.delenv('ODT_FLAG_EXPOSICAO_MOEDA', raising=False)
    from engine.storage import exposicao_moeda

    chamadas = []
    verifica_original = exposicao_moeda.verifica_exposicao_moeda

    def espiao(*args, **kwargs):
        chamadas.append((args, kwargs))
        return verifica_original(*args, **kwargs)

    monkeypatch.setattr(exposicao_moeda, 'verifica_exposicao_moeda', espiao)
    E = 1000800
    E2 = E + 900
    feeds = {s: fx._BatchFeed([E - 120], last_rx=E - 33) for s in runner.PAIRS}
    rx_schedule = (E-33, E-3, E+2, E+32, E2-33, E2-3, E2+2, E2+32)
    code, buy_at, out = await fx._run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=feeds,
        rx_schedule=rx_schedule, bar_schedule=((E2 - 33, E + 780),),
        poc_overrides={804: dict(status='open', is_sold=0),
                       805: dict(status='open', is_sold=0)},
        extra_argv=('--perfil-demo-96', '--max-minutes', '25', '--symbols',
                    'frxEURUSD,frxGBPUSD'),
        stop_at_clock=E2 + 120)

    # Saida bounded com 2 contratos abertos via STOP do dono.
    # rc 3/manual_review_unknown exigiria deadline --max-minutes em monotonic REAL (:10573/:12055), inviavel em teste.
    assert code == 4 and out['status'] == 'stopped_by_owner'
    assert 'startup_drain' in out and out['startup_drain'] == []
    assert len(buy_at) == 2
    assert E <= buy_at[0] < E + 2
    assert E2 <= buy_at[1] < E2 + 2
    with sqlite3.connect(tmp_path / 'a.sqlite') as conn:
        estados = dict(conn.execute(
            "SELECT s.symbol, oi.state FROM order_intents oi "
            "JOIN decisions d ON d.id=oi.decision_id "
            "JOIN signals s ON s.id=d.signal_id "
            "WHERE oi.contract_id IS NOT NULL").fetchall())
    assert estados == {'frxEURUSD': 'bought_unrecorded',
                       'frxGBPUSD': 'bought_unrecorded'}
    cycle_log = (tmp_path / 'work' / 'cycle-log.jsonl').read_text()
    cycle_rows = [json.loads(line) for line in cycle_log.splitlines() if line.strip()]
    assert any(row.get('gate_reason') == 'par_ocupado_contrato_aberto'
               and row.get('symbol') == 'frxEURUSD' for row in cycle_rows)
    assert 'exposicao_moeda' not in cycle_log
    assert chamadas == []
