"""Scorecard de evidência por agente: estatística determinística, sem IA.

Adaptado do ai-hedge-fund (MIT): scorecard/strategies.py (t-stat, win rate,
drawdown, share of pnl) e fund/spec.py AllocationPolicy
(`weight = mandate * clip(1 + slope * t, floor, cap)`, min_evidence=20,
slope=0.25, floor=0.25, cap=2.0). Fonte: vendor/ai-hedge-fund/hedge_fund/.
Ver docs/reference-thresholds.md e docs/THIRD_PARTY_AGENT_KNOWLEDGE.md.

Diagnóstico SOMBRA: este módulo NÃO muda peso ativo nem promove agente
(a regra ativa continua sendo a da tarefa 16). Serve para medir, com a mesma
matemática do multi-manager/quant desk, qual agente tem evidência real.
Nenhuma promoção de peso pode sair desta estatística.

Isolamento (feedback das revisões da frente de debate/memória):
- por produto E origem: chave (agent, symbol, direction, duration_s, broker,
  product, environment, provenance) — nunca mistura ativos, direções, prazos,
  brokers, produtos, ambientes (demo/paper/backtest) nem proveniências
  (contrato demo confirmado vs proxy de preço vs backtest) numa mesma série;
- temporal duplo: o corte as_of exige que o RESULTADO (resolved_ts) e a
  GERAÇÃO do registro (generated_ts) já existissem no instante consultado —
  um registro liquidado/gerado depois não vaza para um backtest.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite, sqrt
from statistics import mean, stdev

MIN_EVIDENCE = 20
SLOPE = 0.25
FLOOR = 0.25
CAP = 2.0

ENVIRONMENTS = ("demo", "paper", "backtest")
MAX_PAYOUT = 5.0  # payouts reais ficam muito abaixo; acima disso é erro de dado


@dataclass(frozen=True)
class ScoredDecision:
    """Uma decisão com resultado, pronta para pontuar.

    broker/product/environment/provenance identificam a origem completa do
    resultado; environment é demo (contrato confirmado), paper (proxy de
    preço) ou backtest. generated_ts: quando o registro foi gerado de fato —
    defesa contra registros escritos depois do resultado que representam.
    """

    agent: str
    symbol: str
    direction: str
    duration_s: int
    broker: str
    product: str
    environment: str
    provenance: str
    approve: bool
    outcome: str          # win | loss | void
    payout: float         # payout TOTAL (stake+lucro, ex.: 1.9); retorno por decisão via taxa_de_total
    decided_ts: int
    resolved_ts: int
    generated_ts: int


@dataclass(frozen=True)
class AgentScore:
    agent: str
    symbol: str
    direction: str
    duration_s: int
    broker: str
    product: str
    environment: str
    provenance: str
    n: int
    win_rate: float
    mean_return: float
    t_stat: float | None      # None com menos de 2 observações ou variância zero
    max_drawdown: float
    multiplier: float         # peso sugerido (diagnóstico), regra AllocationPolicy


def _validate(d: ScoredDecision) -> None:
    """Validações numéricas e de identidade: dado inválido aborta (fail closed)."""
    if not d.agent or not d.symbol or not d.direction:
        raise ValueError("agent/symbol/direction obrigatórios")
    if not d.broker or not d.product or not d.provenance:
        raise ValueError("broker/product/provenance obrigatórios")
    if d.environment not in ENVIRONMENTS:
        raise ValueError(f"environment deve ser um de {ENVIRONMENTS}")
    if d.duration_s <= 0:
        raise ValueError("duration_s deve ser positivo")
    if not (0 <= d.payout <= MAX_PAYOUT):
        raise ValueError("payout fora da faixa plausível")
    if d.payout <= 1.0:
        # taxa NAO e aceita: convencao unica payout TOTAL; erro logado
        # (decisao do dono 2026-12-02 12:49)
        import logging
        logging.getLogger('odt.cadeia').error(
            'scorecard_payout_taxa_rejeitada payout=%r', d.payout)
        raise ValueError("payout deve ser TOTAL (>1), taxa rejeitada")
    if d.decided_ts < 0 or d.resolved_ts < 0 or d.generated_ts < 0:
        raise ValueError("timestamps negativos")
    if d.outcome in ("win", "loss") and d.resolved_ts < d.decided_ts:
        raise ValueError("resultado anterior à decisão")


def return_of(decision: ScoredDecision) -> float:
    """Retorno por decisão alinhada ao voto: aprovar e ganhar = +taxa
    (payout_total - 1, via helper unico); aprovar e perder = -1;
    rejeitar não entra na série (não houve entrada)."""
    if decision.outcome == "win":
        from engine.storage.medidor_estatistica import taxa_de_total
        return taxa_de_total(decision.payout)
    if decision.outcome == "loss":
        return -1.0
    return 0.0


def multiplier(t_stat: float | None, n: int, *,
               min_evidence: int = MIN_EVIDENCE, slope: float = SLOPE,
               floor: float = FLOOR, cap: float = CAP) -> float:
    """Regra do AllocationPolicy original: sem evidência mínima, peso intacto;
    piso mantém o agente cortado produzindo para poder recuperar peso.
    Parâmetros inválidos são recusados (mesmos limites do modelo upstream)."""
    if not (0 < floor <= 1):
        raise ValueError("floor deve estar em (0, 1]")
    if cap < 1:
        raise ValueError("cap deve ser >= 1")
    if slope < 0 or min_evidence < 2:
        raise ValueError("slope >= 0 e min_evidence >= 2")
    if t_stat is None or n < min_evidence:
        return 1.0
    return min(cap, max(floor, 1 + slope * t_stat))


def _max_drawdown(returns: list[float]) -> float:
    peak = 0.0
    equity = 0.0
    worst = 0.0
    for r in returns:
        equity += r
        peak = max(peak, equity)
        worst = min(worst, equity - peak)
    return worst


def score_decisions(
    decisions: list[ScoredDecision],
    *,
    as_of_ts: int | None = None,
    only_approved: bool = True,
) -> list[AgentScore]:
    """Pontua pela chave completa (agente, produto, ambiente e proveniência).

    as_of_ts: corte point-in-time duplo — só entram decisões com
    resolved_ts <= as_of_ts E generated_ts <= as_of_ts.
    only_approved: votos de rejeição não geram entrada; a série de retorno
    considera só decisões aprovadas (o "não entrar" não tem P&L binário).
    """
    if as_of_ts is not None:
        decisions = [
            d for d in decisions
            if d.resolved_ts <= as_of_ts and d.generated_ts <= as_of_ts
        ]
    groups: dict[tuple, list[ScoredDecision]] = {}
    for d in decisions:
        if only_approved and not d.approve:
            continue
        if d.outcome not in ("win", "loss"):
            continue
        _validate(d)
        key = (d.agent, d.symbol, d.direction, d.duration_s,
               d.broker, d.product, d.environment, d.provenance)
        groups.setdefault(key, []).append(d)

    scores: list[AgentScore] = []
    for key, group in sorted(groups.items()):
        agent, symbol, direction, duration_s, broker, product, env, prov = key
        group = sorted(group, key=lambda d: d.resolved_ts)
        returns = [return_of(d) for d in group]
        n = len(returns)
        wins = sum(1 for r in returns if r > 0)
        avg = mean(returns)
        t_stat = None
        if n >= 2:
            sd = stdev(returns)
            if sd > 0:
                t_stat = avg / sd * sqrt(n)
        scores.append(AgentScore(
            agent=agent, symbol=symbol, direction=direction, duration_s=duration_s,
            broker=broker, product=product, environment=env, provenance=prov,
            n=n, win_rate=wins / n, mean_return=avg, t_stat=t_stat,
            max_drawdown=_max_drawdown(returns),
            multiplier=multiplier(t_stat, n),
        ))
    return scores


def from_memory_entries(entries, *, broker: str, product: str, environment: str,
                        provenance: str, duration_s: int, payout: float,
                        generated_ts: int) -> list[ScoredDecision]:
    """Converte MemoryEntry com outcome observado (engine/agents/memory.py) em
    decisões pontuáveis. Origem (broker/product/environment/provenance),
    duração, payout e horário real de geração são OBRIGATÓRIOS e explícitos:
    nada é assumido — payout ausente significa não pontuar (fail closed)."""
    if not isfinite(payout) or not (0 < payout <= MAX_PAYOUT):
        raise ValueError("payout explícito obrigatório e plausível")
    if generated_ts < 0:
        raise ValueError("generated_ts inválido")
    decisions = []
    for e in entries:
        if e.outcome not in ("win", "loss"):
            continue
        resolved = int(e.resolved_ts or 0)
        decisions.append(ScoredDecision(
            agent=e.vote_agent, symbol=e.symbol, direction=e.direction,
            duration_s=duration_s, broker=broker, product=product,
            environment=environment, provenance=provenance,
            approve=e.approve, outcome=e.outcome,
            payout=payout, decided_ts=e.decided_ts,
            resolved_ts=resolved, generated_ts=generated_ts,
        ))
    return decisions
