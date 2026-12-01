"""Replay temporal do scorecard sobre a memória (tarefa 139).

Recalcula o scorecard (tarefa 138) em cada corte temporal, como um backtest:
para cada instante de corte, só entram decisões cujo resultado E cujo registro
já existiam naquele instante. Serve para ver a evolução da evidência de cada
agente ao longo do tempo e para provar, por construção, que nenhuma pontuação
usa informação do futuro (sem lookahead, sem backfill tardio).

Determinístico, sem IA e sem rede. Diagnóstico sombra.
"""
from __future__ import annotations

from dataclasses import dataclass

from engine.agents.evidence_scorecard import AgentScore, ScoredDecision, score_decisions


@dataclass(frozen=True)
class ReplaySnapshot:
    """Estado do scorecard num corte temporal."""
    as_of_ts: int
    scores: tuple[AgentScore, ...]


def replay_cuts(decisions: list[ScoredDecision], *,
                step_s: int | None = None,
                cuts: list[int] | None = None) -> list[ReplaySnapshot]:
    """Recalcula o scorecard em cada corte.

    cuts explícitos têm prioridade. Sem eles, gera cortes a cada step_s
    segundos entre o primeiro e o último registro gerado (step_s obrigatório
    nesse caso). Sem decisões, devolve lista vazia.
    """
    if not decisions:
        return []
    if cuts is None:
        if step_s is None or step_s <= 0:
            raise ValueError("informe cuts explícitos ou step_s > 0")
        start = min(d.generated_ts for d in decisions)
        end = max(d.generated_ts for d in decisions)
        cuts = list(range(start, end + 1, step_s))
        if cuts[-1] != end:
            cuts.append(end)
    return [
        ReplaySnapshot(as_of_ts=cut, scores=tuple(score_decisions(decisions, as_of_ts=cut)))
        for cut in sorted(cuts)
    ]


def multiplier_series(snapshots: list[ReplaySnapshot], *,
                      agent: str, symbol: str, direction: str,
                      duration_s: int, broker: str, product: str,
                      environment: str, provenance: str) -> list[tuple[int, float]]:
    """Evolução do multiplicador sugerido de um produto ao longo dos cortes.
    A chave é completa: origem (broker/product/environment/provenance) incluída."""
    series = []
    for snap in snapshots:
        for s in snap.scores:
            if (s.agent, s.symbol, s.direction, s.duration_s,
                    s.broker, s.product, s.environment, s.provenance) == (
                    agent, symbol, direction, duration_s,
                    broker, product, environment, provenance):
                series.append((snap.as_of_ts, s.multiplier))
                break
        else:
            series.append((snap.as_of_ts, 1.0))  # sem evidência ainda: peso intacto
    return series
