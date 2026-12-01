"""CLI: scorecard de evidência dos agentes sobre a memória persistente.

Uso: python scripts/run_evidence_scorecard.py [caminho.sqlite] [--as-of EPOCH]

Lê a tabela agent_memory (com escopo por linha) e imprime, por produto e
origem (agente/ativo/direção/prazo/broker/produto/ambiente/proveniência), n,
taxa de acerto, retorno médio, t-stat, drawdown e multiplicador sugerido.
Linhas sem escopo legível não entram (fail closed). Diagnóstico sombra:
não muda peso ativo e nunca mistura demo, proxy e backtest.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys

from engine.agents.evidence_scorecard import ScoredDecision, score_decisions


def _decisions_from_rows(rows) -> list[ScoredDecision]:
    """Linha sem escopo legível, sem registered_ts ou sem payout registrado
    (join com paper_positions) não entra: o placar nunca inventa valores."""
    decisions = []
    for (agent, symbol, direction, approve, outcome, decided, resolved,
         scope, payout) in rows:
        try:
            sc = json.loads(scope)
            duration_s = int(sc["duration_s"])
            broker = str(sc["broker"]); product = str(sc["product"])
            environment = str(sc["environment"]); provenance = str(sc["provenance_class"])
            generated = int(sc["registered_ts"])
            payout = float(payout)
        except (ValueError, TypeError, KeyError):
            continue  # fail closed
        decisions.append(ScoredDecision(
            agent=agent, symbol=symbol, direction=direction,
            duration_s=duration_s, broker=broker, product=product,
            environment=environment, provenance=provenance,
            approve=bool(approve), outcome=outcome, payout=payout,
            decided_ts=int(decided), resolved_ts=int(resolved),
            generated_ts=generated))
    return decisions


def build_report(db_path: str, *, as_of_ts: int | None = None) -> str:
    conn = sqlite3.connect(db_path)
    try:
        try:
            rows = conn.execute(
                "SELECT m.vote_agent, m.symbol, m.direction, m.vote_approve,"
                " m.outcome, m.decided_ts, m.resolved_ts, m.scope, p.payout"
                " FROM agent_memory m"
                " JOIN paper_positions p ON m.signal_id LIKE p.position_id || '#%'"
                " WHERE m.outcome IN ('win','loss')").fetchall()
        except sqlite3.OperationalError:
            rows = []  # sem paper_positions: nada com payout registrado
    finally:
        conn.close()
    decisions = _decisions_from_rows(rows)
    scores = score_decisions(decisions, as_of_ts=as_of_ts)
    if not scores:
        return "Nenhuma decisão com resultado, escopo legível e payout registrado para pontuar."
    lines = ["Scorecard de evidência (diagnóstico sombra, não move peso ativo):",
             "agente | ativo | direção | prazo | ambiente | proveniência | n |"
             " acerto | retorno médio | t-stat | drawdown | multiplicador sugerido"]
    for s in scores:
        t = f"{s.t_stat:.2f}" if s.t_stat is not None else "n/d"
        lines.append(
            f"{s.agent} | {s.symbol} | {s.direction} | {s.duration_s}s | "
            f"{s.environment} | {s.provenance} | {s.n} | "
            f"{s.win_rate:.0%} | {s.mean_return:+.3f} | {t} | {s.max_drawdown:+.2f} | {s.multiplier:.2f}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("db", nargs="?", default="data/omnidayt.sqlite")
    parser.add_argument("--as-of", type=int, default=None,
                        help="epoch UTC: só resultados E registros gerados até esse instante")
    args = parser.parse_args(argv)
    print(build_report(args.db, as_of_ts=args.as_of))
    return 0


if __name__ == "__main__":
    sys.exit(main())
