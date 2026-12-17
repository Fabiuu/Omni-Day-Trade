"""Balões de fala dos agentes ligados em GET /live (lote B).

Contrato de dados: cada balão mostrado na interface vem SEMPRE de um voto
real registrado (tabela votes / journal) — texto verbatim do rationale.
Nenhum texto é inventado, resumido ou reescrito fora do voto registrado.

Sem voto ou sem rationale registrado, o balão nasce marcado
`unavailable=True` com o placeholder explícito PLACEHOLDER_NO_RECORD, para
a UI renderizar esmaecido. Um balão placeholder nunca finge ser fala do
agente.

Consumidor: GET /live (engine/api/main.py) monta os balões dos votos da
última decisão no campo aditivo speech_balloons, sem alterar for/against.
Este módulo segue só contrato + montagem, sem código de interface, sem
rede e sem chamada de IA.
"""
from __future__ import annotations

from dataclasses import dataclass

# Placeholder explícito e único: a UI distinto fala real de ausência.
PLACEHOLDER_NO_RECORD = "(sem raciocínio registrado)"


@dataclass(frozen=True)
class SpeechBalloon:
    """Um balão na tela = um voto real registrado, com proveniência."""

    agent: str
    text: str           # rationale verbatim do voto registrado, ou o placeholder
    approve: bool
    confidence: float
    signal_id: int
    origin: str         # sempre "journal": de onde o texto saiu
    unavailable: bool   # True = ausência honesta, UI esmaece


def balloons_from_vote_rows(vote_rows: list[dict]) -> list[SpeechBalloon]:
    """Monta balões a partir de linhas da tabela votes (ou do journal).

    Cada linha precisa de agent_name, approve, confidence, rationale e
    signal_id — o mesmo formato já persistido pelo orquestrador. A ordem de
    entrada é preservada (ordem de registro). Nenhum campo extra é aceito
    no texto: `text` é o rationale verbatim ou o placeholder marcado.
    """
    balloons: list[SpeechBalloon] = []
    for row in vote_rows:
        rationale = row.get("rationale")
        has_text = isinstance(rationale, str) and rationale.strip() != ""
        balloons.append(
            SpeechBalloon(
                agent=str(row["agent_name"]),
                text=rationale if has_text else PLACEHOLDER_NO_RECORD,
                approve=bool(row["approve"]),
                confidence=float(row["confidence"]),
                signal_id=int(row["signal_id"]),
                origin="journal",
                unavailable=not has_text,
            )
        )
    return balloons
