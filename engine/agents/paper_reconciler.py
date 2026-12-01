"""Reconciliador de decisões paper pelo preço (tarefa 140).

Fecha o ciclo de simulação sem NENHUMA chamada à Deriv e sem ordem alguma:
uma decisão simulada vira win/loss/void comparando o spot de entrada com o
spot no vencimento (entry_ts + duration_s), usando uma fonte de preço
injetada (ex.: ticks/candles já gravados pelo TickRecorder).

Contrato rise/fall: CALL vence se spot_vencimento > spot_entrada; PUT vence
se spot_vencimento < spot_entrada; empate exato é void (regra conservadora:
nem acerto nem erro entram no placar).

Determinístico, puro, sem IO: a fonte de preço é um callable injetado.
A gravação na memória/placar fica no wiring (PR separado).
"""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import Callable

# Tolerância para casar o tick do vencimento: o stream não garante um tick no
# segundo exato, então aceita o primeiro tick dentro da janela.
DEFAULT_TOLERANCE_S = 5


@dataclass(frozen=True)
class PaperPosition:
    """Decisão simulada aguardando resultado."""
    position_id: str
    symbol: str
    direction: str            # "CALL" (rise) ou "PUT" (fall)
    entry_ts: int
    entry_spot: float
    duration_s: int


@dataclass(frozen=True)
class PaperOutcome:
    """Resultado reconciliado pelo preço.

    latency_s: atraso exato entre o vencimento teórico (entry_ts+duration_s)
    e o tick usado — sempre rotulado, nunca escondido.
    proxy=True e calibrated=False SEMPRE: é uma simulação por preço, não um
    resultado de contrato real. Nenhuma promoção de peso pode sair daqui sem
    acurácia medida em resultado calibrado (regra do projeto)."""
    position_id: str
    outcome: str              # "win" | "loss" | "void"
    exit_ts: int
    exit_spot: float
    latency_s: int = 0
    reason: str = ""
    proxy: bool = True
    calibrated: bool = False


def reconcile(position: PaperPosition,
              spot_at: Callable[[str, int, int], tuple[int, float] | None],
              *, tolerance_s: int = DEFAULT_TOLERANCE_S) -> PaperOutcome | None:
    """Resolve uma posição paper.

    spot_at(symbol, earliest_ts, latest_ts) devolve (ts, preço) do primeiro
    tick na janela [earliest, latest], ou None se não houver dado. Devolve
    None quando o vencimento ainda não tem preço disponível (posição segue
    pendente; chamar de novo depois).
    """
    # validações: ativo, tempo, quantidade (preço) finita e positiva
    if not position.symbol or not isinstance(position.symbol, str):
        raise ValueError("symbol obrigatório")
    if position.direction not in ("CALL", "PUT"):
        raise ValueError("direction deve ser CALL ou PUT")
    if type(position.duration_s) is not int or position.duration_s <= 0:
        raise ValueError("duration_s deve ser inteiro positivo")
    if not isfinite(position.entry_spot) or position.entry_spot <= 0:
        raise ValueError("entry_spot deve ser finito e positivo")
    if type(position.entry_ts) is not int or position.entry_ts < 0:
        raise ValueError("entry_ts inválido")
    if type(tolerance_s) is not int or not 0 <= tolerance_s <= 5:
        raise ValueError("tolerance_s deve ser inteiro entre 0 e 5")
    target = position.entry_ts + position.duration_s
    hit = spot_at(position.symbol, target, target + tolerance_s)
    if hit is None:
        return None
    exit_ts, exit_spot = hit
    if not isfinite(exit_spot) or exit_spot <= 0:
        raise ValueError("exit_spot deve ser finito e positivo")
    if type(exit_ts) is not int:
        raise ValueError("exit_ts deve ser inteiro")
    latency = exit_ts - target
    if not 0 <= latency <= tolerance_s:
        raise ValueError("tick fora da janela de tolerância")
    if exit_spot == position.entry_spot:
        return PaperOutcome(position.position_id, "void", exit_ts, exit_spot,
                            latency_s=latency, reason="empate exato no vencimento")
    won = (exit_spot > position.entry_spot) if position.direction == "CALL" \
        else (exit_spot < position.entry_spot)
    return PaperOutcome(position.position_id, "win" if won else "loss",
                        exit_ts, exit_spot, latency_s=latency)


def reconcile_many(positions: list[PaperPosition],
                   spot_at: Callable[[str, int, int], tuple[int, float] | None],
                   *, tolerance_s: int = DEFAULT_TOLERANCE_S
                   ) -> tuple[list[PaperOutcome], list[PaperPosition]]:
    """Resolve o que já tem preço; devolve (outcomes, ainda_pendentes)."""
    outcomes: list[PaperOutcome] = []
    pending: list[PaperPosition] = []
    for pos in positions:
        result = reconcile(pos, spot_at, tolerance_s=tolerance_s)
        (outcomes if result is not None else pending).append(result if result is not None else pos)
    return outcomes, pending
