"""Tarefa 138: scorecard de evidência por agente (determinístico, sem IA)."""
import pytest

from engine.agents.evidence_scorecard import (
    CAP,
    FLOOR,
    ScoredDecision,
    multiplier,
    return_of,
    score_decisions,
)


def _dec(agent="favor", symbol="R_100", direction="CALL", duration=120, approve=True,
         outcome="win", payout=1.9, decided=None, resolved=1_700_000_300,
         generated=None, environment="paper", provenance="paper_price_proxy",
         broker="deriv", product="options_rise_fall"):
    decided = resolved - 300 if decided is None else decided
    return ScoredDecision(
        agent=agent, symbol=symbol, direction=direction, duration_s=duration,
        broker=broker, product=product, environment=environment,
        provenance=provenance,
        approve=approve, outcome=outcome, payout=payout, decided_ts=decided,
        resolved_ts=resolved,
        generated_ts=resolved if generated is None else generated,
    )


def test_return_of_binary_outcomes():
    assert return_of(_dec(outcome="win", payout=1.9)) == pytest.approx(0.9)
    assert return_of(_dec(outcome="loss")) == -1.0
    assert return_of(_dec(outcome="void")) == 0.0


def test_multiplier_rule_matches_upstream():
    # Sem evidência mínima: peso intacto (regra "shrunk to the mandate")
    assert multiplier(None, 100) == 1.0
    assert multiplier(3.0, 19) == 1.0
    # Com evidência: 1 + 0.25*t, com piso e teto
    assert multiplier(1.0, 20) == 1.25
    assert multiplier(-4.0, 20) == FLOOR
    assert multiplier(10.0, 20) == CAP
    with pytest.raises(ValueError):
        multiplier(1.0, 20, floor=0)  # piso inválido recusado (upstream exige > 0)
    with pytest.raises(ValueError):
        multiplier(1.0, 20, cap=0.5)


def test_score_groups_by_product_never_mixing():
    decisions = [
        _dec(symbol="R_100", outcome="win"),
        _dec(symbol="R_75", outcome="loss"),      # outro ativo
        _dec(direction="PUT", outcome="loss"),    # outra direção
        _dec(duration=300, outcome="loss"),       # outro prazo
        _dec(environment="demo", provenance="confirmed_demo_contract",
             outcome="loss"),                     # outro ambiente/proveniência
        _dec(product="options_touch", outcome="loss"),  # outro produto
    ]
    scores = score_decisions(decisions)
    assert len(scores) == 6  # cada produto/origem isolado
    by_symbol = {(s.symbol, s.direction, s.duration_s) for s in scores}
    assert ("R_100", "CALL", 120) in by_symbol
    assert ("R_75", "CALL", 120) in by_symbol
    assert ("R_100", "PUT", 120) in by_symbol
    assert ("R_100", "CALL", 300) in by_symbol


def test_score_math_on_known_series():
    # 3 wins (+0.9) e 1 loss (-1): mean=0.425, série conhecida
    decisions = [_dec(outcome="win", resolved=1_700_000_000 + i * 300) for i in range(3)]
    decisions.append(_dec(outcome="loss", resolved=1_700_001_200))
    [score] = score_decisions(decisions)
    assert score.n == 4
    assert score.win_rate == 0.75
    assert score.mean_return == pytest.approx(0.425)
    assert score.t_stat is not None
    # drawdown: sobe 0.9*3=2.7, cai para 1.7 -> drawdown -1.0
    assert score.max_drawdown == pytest.approx(-1.0)


def test_as_of_blocks_future_results_and_future_generated():
    past = _dec(resolved=1_000_000_300, generated=1_000_000_300)
    future_result = _dec(resolved=2_000_000_300, generated=2_000_000_300)
    # resultado antigo, mas REGISTRO gerado depois do corte (backfill tardio)
    late_generated = _dec(resolved=1_000_000_300, generated=1_500_000_000)
    scores = score_decisions([past, future_result, late_generated], as_of_ts=1_100_000_000)
    assert len(scores) == 1
    assert scores[0].n == 1


def test_rejected_votes_and_voids_do_not_enter_series():
    decisions = [
        _dec(approve=False, outcome="win"),   # rejeitou: sem entrada, sem P&L
        _dec(outcome="void"),
        _dec(outcome="win"),
    ]
    [score] = score_decisions(decisions)
    assert score.n == 1
    assert score.win_rate == 1.0


def test_t_stat_none_with_single_observation_or_zero_variance():
    [one] = score_decisions([_dec()])
    assert one.t_stat is None
    # variância zero: todos wins idênticos -> t_stat None, não divisão por zero
    scores = score_decisions([_dec(resolved=1_700_000_000 + i) for i in range(3)])
    assert scores[0].t_stat is None


def test_agents_scored_independently():
    decisions = [_dec(agent="favor", outcome="win")] + [
        _dec(agent="contra", outcome="loss") for _ in range(2)
    ]
    scores = {s.agent: s for s in score_decisions(decisions)}
    assert scores["favor"].win_rate == 1.0
    assert scores["contra"].win_rate == 0.0


def test_cli_report_over_memory_db(tmp_path):
    import json
    import sqlite3
    from engine.models import Vote
    from engine.agents.memory import AgentMemoryStore
    from scripts.run_evidence_scorecard import build_report

    scope = json.dumps({"broker": "deriv", "asset_class": "synthetic_index",
                        "product": "options_rise_fall", "symbol": "R_100",
                        "environment": "paper", "duration_s": 60,
                        "provenance_class": "paper_price_proxy",
                        "registered_ts": 1_500}, sort_keys=True)
    conn = sqlite3.connect(tmp_path / "mem.sqlite")
    conn.execute("CREATE TABLE paper_positions (position_id TEXT PRIMARY KEY,"
                 " payout REAL NOT NULL)")
    store = AgentMemoryStore(conn)
    for i in range(25):
        conn.execute("INSERT INTO paper_positions (position_id, payout)"
                     " VALUES (?, 1.9)", (f"s{i}",))
        store.store_decision(
            signal_id=f"s{i}#favor", symbol="R_100", direction="CALL", regime="trend",
            vote=Vote(agent_name="favor", approve=True, confidence=1.0,
                      rationale="x"),
            model="m", decided_ts=1_000 + i * 1000, scope=scope)
    conn.commit()
    for i in range(25):
        store.mark_outcome(f"s{i}#favor", "win", 2_000 + i * 1000)
    conn.commit(); conn.close()
    report = build_report(str(tmp_path / "mem.sqlite"))
    assert "favor | R_100 | CALL | 60s | paper | paper_price_proxy | 25 | 100%" in report
    assert "multiplicador sugerido" in report


def test_cli_ignores_rows_without_payout_or_scope(tmp_path):
    import sqlite3
    from engine.models import Vote
    from engine.agents.memory import AgentMemoryStore
    from scripts.run_evidence_scorecard import build_report

    conn = sqlite3.connect(tmp_path / "mem.sqlite")
    store = AgentMemoryStore(conn)  # escopo default legacy_unscoped: não entra
    store.store_decision(
        signal_id="s0", symbol="R_100", direction="CALL", regime="trend",
        vote=Vote(agent_name="favor", approve=True, confidence=1.0, rationale="x"),
        decided_ts=1_000)
    conn.commit()
    store.mark_outcome("s0", "win", 2_000)
    conn.commit(); conn.close()
    assert "Nenhuma decisão" in build_report(str(tmp_path / "mem.sqlite"))


def test_invalid_decision_fails_closed():
    import pytest
    from engine.agents.evidence_scorecard import score_decisions
    with pytest.raises(ValueError):
        score_decisions([_dec(environment="live")])   # ambiente fora da lista
    with pytest.raises(ValueError):
        score_decisions([_dec(broker="")])            # origem incompleta
    with pytest.raises(ValueError):
        score_decisions([_dec(payout=99.0)])          # payout absurdo
    with pytest.raises(ValueError):
        score_decisions([_dec(decided=9_999, resolved=100)])  # antes da decisão
