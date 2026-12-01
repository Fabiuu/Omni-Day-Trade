"""Medidor de confiança 0-100% por sinal, auditável, em sombra.

Regra: score só usa dados do próprio domínio (BINARY lê só binárias).
Peso de cada agente vem SOMENTE da acurácia medida no scoreboard.
Nunca fingir calibração: calibrated=False enquanto não houver amostra mínima de resultados reais da demo.
Cada componente é rastreável (qual agente, qual voto, qual peso, de qual amostra).
Corte/veto real zera o score e diz o motivo.
Determinístico, sem aleatoriedade, sem rede, sem segredos.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from engine.data.market_domain import MarketDomain
from engine.models import Regime, Vote
from engine.signals.price_structure import price_structure_to_json


# Constante documentada: mínimo de votos elegíveis (com resultado real comprovado no journal)
# para considerar o agente "calibrado". Valor alinhado com PROMOTION_MIN_VOTES do scoreboard.
MIN_ELIGIBLE_VOTES_FOR_CALIBRATION = 30


@dataclass(frozen=True)
class ConfidenceComponent:
    """Contribuição rastreável de um agente para o score."""
    agent_name: str
    vote_approve: bool
    vote_confidence: float
    weight: float
    eligible_votes: int  # amostra de votos com resultado comprovado
    correct_votes: int   # quantos desses o agente acertou
    contribution: float  # contribuição ponderada para o score (0..1)
    has_history: bool    # True se eligible_votes >= MIN_ELIGIBLE_VOTES_FOR_CALIBRATION


@dataclass(frozen=True)
class ConfidenceReport:
    """Relatório de confiança do sinal."""
    score: int                    # 0 a 100
    componentes: dict[str, float] # nome -> contribuição (0..100)
    razoes: list[str]             # razões curtas em português
    domain: str                   # "binary"
    calibrated: bool              # False enquanto não houver amostra mínima real
    price_structure: dict | None = None  # T73: estrutura de preço (shadow, não altera score)


def compute_confidence(
    votes: list[Vote],
    scoreboard_stats: dict[str, tuple[int, int, float]],  # agent_name -> (eligible, correct, accuracy)
    regime: Regime,
    domain: MarketDomain,
    cuts: list[dict],
    *,
    symbol: Optional[str] = None,
    allowed_symbols: Optional[frozenset] = None,
    price_structure: dict | None = None,
) -> ConfidenceReport:
    """Calcula a confiança 0-100% do sinal.

    Args:
        votes: Lista de votos (agentes ativos + sombra) da decisão atual.
        scoreboard_stats: Dict com estatísticas do scoreboard por agente.
                         Chave: agent_name, Valor: (eligible, correct, accuracy).
        regime: Regime de mercado atual.
        domain: Domínio do mercado (BINARY).
        cuts: Lista de cortes/vetos reais ocorridos no funil.
        price_structure: Estrutura de preço (T73, shadow indicator, não altera score).

    Returns:
        ConfidenceReport com score, componentes, razões, domain e calibrated.
    """
    # Converte price_structure para formato JSON-serializável se presente (feito antes dos early returns)
    price_structure_json = None
    if price_structure is not None:
        price_structure_json = price_structure_to_json(price_structure)

    # Regra 1: dados de outro domínio são rejeitados (nunca misturados).
    if symbol is not None and allowed_symbols is not None and symbol not in allowed_symbols:
        raise ValueError(f"símbolo {symbol!r} fora do domínio {domain.value}")

    # Regra 5: corte/veto real zera o score e diz o motivo
    if cuts:
        veto_reasons = [f"{c.get('stage', '?')}: {c.get('reason', '?')}" for c in cuts]
        return ConfidenceReport(
            score=0,
            componentes={},
            razoes=["veto/bloqueio: " + "; ".join(veto_reasons)],
            domain=domain.value,
            calibrated=False,
            price_structure=price_structure_json,
        )

    # Se não há votos, score 0
    if not votes:
        return ConfidenceReport(
            score=0,
            componentes={},
            razoes=["sem votos"],
            domain=domain.value,
            calibrated=False,
            price_structure=price_structure_json,
        )

    # Regra 1: score só usa dados do próprio domínio.
    # O domain já vem do orquestrador filtrado; aqui apenas validamos consistência.
    # (O orquestrador já garante que símbolos do outro domínio não chegam aqui.)

    # Calcula componentes por agente
    components = []
    total_weighted_approve = 0.0
    total_weighted_confidence = 0.0
    total_weight = 0.0
    any_calibrated = False

    for vote in votes:
        agent_name = vote.agent_name
        stats = scoreboard_stats.get(agent_name, (0, 0, 0.0))
        eligible, correct, accuracy = stats

        # Regra 2: peso vem SOMENTE da acurácia medida no scoreboard
        # Agente sem amostra mínima (eligible < MIN_ELIGIBLE_VOTES_FOR_CALIBRATION) pesa 0
        has_history = eligible >= MIN_ELIGIBLE_VOTES_FOR_CALIBRATION
        if has_history:
            weight = max(0.1, min(1.0, 0.1 + 0.9 * accuracy))  # mesma fórmula do scoreboard
            any_calibrated = True
        else:
            weight = 0.0

        # Contribuição ponderada: approve * confidence * weight
        # Se approve=True, contribui positivamente; se False, contribui negativamente
        contribution = (1.0 if vote.approve else -1.0) * vote.confidence * weight

        total_weighted_approve += (1.0 if vote.approve else 0.0) * vote.confidence * weight
        total_weighted_confidence += vote.confidence * weight
        total_weight += weight

        components.append(ConfidenceComponent(
            agent_name=agent_name,
            vote_approve=vote.approve,
            vote_confidence=vote.confidence,
            weight=weight,
            eligible_votes=eligible,
            correct_votes=correct,
            contribution=contribution,
            has_history=has_history,
        ))

    # Score base (0-100): soma ponderada de (aprova * confiança) dividida pela soma dos pesos.
    # Peso vem só da acurácia medida; sem histórico o peso é 0 e não aumenta o score.
    if total_weight > 0:
        base_score = (total_weighted_approve / total_weight) * 100
    else:
        base_score = 0.0

    # Clampa em 0-100
    score = int(round(max(0.0, min(100.0, base_score))))

    # Monta componentes para saída (nome -> contribuição em 0..100)
    componentes_dict = {}
    for comp in components:
        # Contribuição em escala 0..100 para exibição
        contrib_display = comp.contribution * 100 if comp.weight > 0 else 0.0
        label = comp.agent_name
        if not comp.has_history:
            label += " (sem histórico)"
        componentes_dict[label] = round(contrib_display, 2)

    # Regra 3: calibrado = False enquanto não houver amostra mínima de resultados reais
    # any_calibrated significa que pelo menos UM agente tem histórico mínimo
    calibrated = any_calibrated

    # Monta razões em português
    razoes = []
    if calibrated:
        razoes.append("calibrado com histórico real")
    else:
        razoes.append("não calibrado: sem amostra mínima de resultados reais")

    # Adiciona info de regime
    razoes.append(f"regime: {regime.value}")

    return ConfidenceReport(
        score=score,
        componentes=componentes_dict,
        razoes=razoes,
        domain=domain.value,
        calibrated=calibrated,
        price_structure=price_structure_json,
    )


def log_confidence(
    decision_logger,
    decision_id: int,
    report: ConfidenceReport,
) -> None:
    """Registra o relatório de confiança no journal via DecisionLogger.

    Usa kind 'dl_confidence' com prefixo dl_.
    Não altera tipos existentes do DecisionLogger.
    """
    payload = {
        "decision_id": decision_id,
        "score": report.score,
        "componentes": report.componentes,
        "razoes": report.razoes,
        "domain": report.domain,
        "calibrated": report.calibrated,
    }
    if report.price_structure is not None:
        payload["price_structure"] = report.price_structure
    # Usa o método interno _log_journal do DecisionLogger
    decision_logger._log_journal("dl_confidence", payload)
