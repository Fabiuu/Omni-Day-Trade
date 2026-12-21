"""Session stake must propagate to every frozen forex call site."""

import json
import sqlite3
from datetime import datetime, timezone
from decimal import Decimal
import pytest

import engine.agents.directional_contract as directional_contract
import engine.agents.directional_selection as directional_selection
from engine.agents.directional_contract import AGENT_IDS
from engine.agents.llm import FakeLlmClient
from engine.agents.team import build_team
from engine.data.forex_proposal import DerivForexProposal, REQUIRED_ENDPOINT
from engine.jobs.forex_demo_host import run_forex_demo, MAJORS_PAIRS as PAIRS
from engine.orchestrator import Orchestrator
from test_directional_selection import S, record
from test_forex_demo_host import fixture


NOW = 1700000000


def _collected():
    records = {agent: record("CALL") for agent in AGENT_IDS}
    return dict(
        records=records,
        received_mono={agent: 100 for agent in records},
        envelope="untrusted-unused",
    )


def _select_orchestrator(stake):
    orch = Orchestrator(conn=sqlite3.connect(":memory:"), agents=[], forex_stake_usd=stake)
    orch.conn.execute("CREATE TABLE journal(ts,kind,payload)")
    return orch


def _select_call(orch):
    return orch.select_forex_votes(
        _collected(),
        trusted_scope=dict(S),
        eligible_symbols=frozenset(["frxEURUSD"]),
        now_mono=100,
        weight_would_be={"favor": 1.8},
    )


def _spy_factory(target, recorded):
    original = target

    def spy(records, **kwargs):
        recorded.append(kwargs.get("trusted_stake"))
        return original(records, **kwargs)

    return spy


def _assert_stake(recorded, expected):
    assert len(recorded) >= 1
    for value in recorded:
        assert value == expected
        assert type(value) is type(expected)


def test_select_forex_votes_usa_stake_da_sessao(monkeypatch):
    built, selected = [], []
    monkeypatch.setattr(
        directional_contract,
        "build_directional_vote",
        _spy_factory(directional_contract.build_directional_vote, built),
    )
    monkeypatch.setattr(
        directional_selection,
        "select",
        _spy_factory(directional_selection.select, selected),
    )
    orch = _select_orchestrator(Decimal("2.35"))
    _select_call(orch)
    _assert_stake(built, Decimal("2.35"))
    _assert_stake(selected, Decimal("2.35"))
    assert len(built) + len(selected) >= 2


def test_select_forex_votes_sem_stake_continua_1(monkeypatch):
    built, selected = [], []
    monkeypatch.setattr(
        directional_contract,
        "build_directional_vote",
        _spy_factory(directional_contract.build_directional_vote, built),
    )
    monkeypatch.setattr(
        directional_selection,
        "select",
        _spy_factory(directional_selection.select, selected),
    )
    orch = _select_orchestrator(None)
    _select_call(orch)
    _assert_stake(built, 1)
    _assert_stake(selected, 1)
    assert len(built) + len(selected) >= 2


def _collect_orchestrator(stake):
    client = FakeLlmClient(
        '{"direction":"CALL","confidence":0.9,"rationale":"deterministic-fixture"}'
    )
    team = build_team(
        client,
        "fake",
        profile="forex_v1",
        directional_enabled=True,
        numeric_directional_enabled=True,
        memory_enabled=False,
    )
    orch = Orchestrator(conn=None, agents=team, forex_stake_usd=stake)
    contexts = {}
    for agent in team:
        if not hasattr(agent, "source_keys"):
            continue
        context = {}
        for key in agent.source_keys:
            if key == "indicators":
                context[key] = {
                    "ema_20": 1.1,
                    "ema_50": 1.0,
                    "macd_hist": 0.01,
                    "adx_14": 30.0,
                    "rsi_14": 55.0,
                }
            elif key == "close":
                context[key] = 1.1
            elif key == "regime":
                context[key] = "normal"
            elif key == "forex_news_packet":
                context[key] = ["fixture-news"]
            elif key == "specialist_votes":
                context[key] = []
            elif key == "synthesis_vote":
                context[key] = {
                    "agent": "synthesis",
                    "status": "available",
                    "action": "CALL",
                    "confidence": 0.9,
                    "rationale": "fixture",
                }
            else:
                context[key] = ["fixture-source"]
        contexts[agent.name] = context
    return orch, client, team, contexts


async def _collect_call(orch, team, contexts):
    from engine.models import Candidate, Direction, SignalSet

    candidate = Candidate(
        signal=SignalSet(symbol="frxEURUSD", epoch=1700000000, indicators={}),
        direction=Direction.CALL,
        payout=0.9,
        duration_s=60,
    )
    return await orch.collect_forex_votes(
        candidate,
        trusted_scope=dict(S),
        eligible_symbols=frozenset(["frxEURUSD"]),
        contexts=contexts,
        monotonic=lambda: 100,
    )


@pytest.mark.asyncio
async def test_collect_forex_votes_usa_stake_da_sessao(monkeypatch):
    built = []
    monkeypatch.setattr(
        directional_contract,
        "build_directional_vote",
        _spy_factory(directional_contract.build_directional_vote, built),
    )
    orch, client, team, contexts = _collect_orchestrator(Decimal("2.35"))
    await _collect_call(orch, team, contexts)
    _assert_stake(built, Decimal("2.35"))


@pytest.mark.asyncio
async def test_collect_forex_votes_sem_stake_continua_1(monkeypatch):
    built = []
    monkeypatch.setattr(
        directional_contract,
        "build_directional_vote",
        _spy_factory(directional_contract.build_directional_vote, built),
    )
    orch, client, team, contexts = _collect_orchestrator(None)
    await _collect_call(orch, team, contexts)
    _assert_stake(built, 1)


def _host_fixture():
    return fixture()


async def _host_run(root, **kwargs):
    agents, client, packet = _host_fixture()
    result = await run_forex_demo(
        root,
        agents=agents,
        packet_provider=packet,
        clock=lambda: datetime.fromtimestamp(NOW, timezone.utc),
        monotonic=lambda: 100.0,
        **kwargs,
    )
    return result, client


def _proposal_adapter():
    requests = []

    async def transport(request):
        requests.append(dict(request))
        return dict(
            msg_type="proposal",
            req_id=request["req_id"],
            echo_req=dict(request),
            proposal=dict(
                id="fixture-only",
                ask_price="1.0",
                payout="1.85" if request["contract_type"] == "CALL" else "1.75",
            ),
        )

    snapshot = dict(
        account_id="fixture-account",
        account_type="demo",
        currency="USD",
        status="active",
        endpoint=REQUIRED_ENDPOINT,
        generation=1,
    )
    adapter = DerivForexProposal(
        transport,
        lambda: dict(snapshot),
        clock=lambda: 100.0,
        stake_usd=Decimal("2.35"),
        account_id="fixture-account",
    )
    return adapter, requests


def _journal_start(report):
    with sqlite3.connect(report["db_path"]) as connection:
        row = connection.execute(
            "SELECT payload FROM journal WHERE kind='forex_demo_host_start'"
        ).fetchone()
    return json.loads(row[0])


@pytest.mark.asyncio
async def test_host_journal_stake_da_sessao(tmp_path):
    adapter, requests = _proposal_adapter()
    report, client = await _host_run(
        tmp_path,
        code_hash="a" * 40,
        forex_proposal_adapter=adapter,
        forex_stake_usd=Decimal("2.35"),
        forex_payout_total_config=None,
    )
    assert len(client.calls) == 18
    assert requests == []
    start = _journal_start(report)
    assert start["stake"] == 2.35
    assert type(start["stake"]) is float


def _baseline_packet(packet_factory, symbol, code):
    value = packet_factory(symbol)
    value["trusted_scope"]["signal_id"] = f"sig-{symbol}-{code}"
    entry_epoch = 1700000900
    value["shadow_baseline_evidence"] = {
        "prices": {
            "symbol": symbol,
            "entry_epoch": entry_epoch,
            "expiry_epoch": entry_epoch + 900,
            "entry_price": Decimal("1.10000"),
            "exit_price": Decimal("1.10010"),
            "provenance": "verified_demo_prices",
        },
        "payouts": {
            "symbol": symbol,
            "entry_epoch": entry_epoch,
            "expiry_epoch": entry_epoch + 900,
            "provenance": "fixture-quote-1",
            "CALL": Decimal("1.85"),
            "PUT": Decimal("1.75"),
        },
    }
    return value


def _baseline_records(root):
    return [json.loads(line) for line in (root / "shadow_baselines.jsonl").read_text().strip().split("\n")]


@pytest.mark.asyncio
async def test_host_baseline_stake_da_sessao(tmp_path):
    agents, client, packet = _host_fixture()

    def provider(symbol):
        return _baseline_packet(packet, symbol, "a")

    await run_forex_demo(
        tmp_path,
        agents=agents,
        packet_provider=provider,
        code_hash="a" * 40,
        forex_stake_usd=Decimal("2.35"),
        forex_payout_total_config="1.75",
    )
    records = _baseline_records(tmp_path)
    assert len(records) == 3
    for expected_symbol, rec in zip(PAIRS, records):
        assert rec["signal_id"] == f"sig-{expected_symbol}-a"
        assert rec["stake"] == "2.35"
        assert type(rec["stake"]) is str


@pytest.mark.asyncio
async def test_host_sem_stake_continua_1(tmp_path):
    agents, client, packet = _host_fixture()

    def provider(symbol):
        return _baseline_packet(packet, symbol, "b")

    report = await run_forex_demo(
        tmp_path,
        agents=agents,
        packet_provider=provider,
        code_hash="b" * 40,
        forex_payout_total_config="1.75",
    )
    start = _journal_start(report)
    assert start["stake"] == 1
    records = _baseline_records(tmp_path)
    assert len(records) == 3
    assert all(rec["stake"] == "1" for rec in records)
