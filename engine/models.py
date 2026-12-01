"""Modelos de dados do motor. Completo: estas estruturas são o contrato entre as camadas."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Direction(str, Enum):
    CALL = "CALL"  # aposta na alta
    PUT = "PUT"    # aposta na baixa


class Mode(str, Enum):
    OBSERVE = "observe"            # analisa e registra o que faria, sem operar
    SUGGEST = "suggest"            # propõe a entrada e espera o clique do usuário
    AUTONOMOUS_DEMO = "autonomous_demo"  # opera sozinho na conta demo


class Regime(str, Enum):
    TREND = "trend"
    SIDEWAYS = "sideways"
    VOLATILE = "volatile"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Tick:
    symbol: str
    epoch: int          # segundos UTC do servidor da Deriv
    quote: float        # preço médio do tick
    pip_size: float
    received_ms: int    # relógio local (time.time_ns() // 1_000_000) na chegada


@dataclass(frozen=True)
class Candle:
    symbol: str
    granularity_s: int  # 60, 300, ...
    epoch: int          # abertura do candle, segundos UTC
    open: float
    high: float
    low: float
    close: float


@dataclass(frozen=True)
class EconEvent:
    release_date: int   # epoch UTC do evento
    currency: str
    event_name: str
    impact: int         # 1 (fraco) a 5 (forte), conforme API da Deriv
    forecast: str = ""
    previous: str = ""
    actual: str = ""


@dataclass
class SignalSet:
    symbol: str
    epoch: int
    indicators: dict[str, float] = field(default_factory=dict)
    regime: Regime = Regime.UNKNOWN
    passed_filters: bool = False
    reasons: list[str] = field(default_factory=list)  # por que passou ou falhou


@dataclass
class Candidate:
    signal: SignalSet
    direction: Direction
    payout: float       # taxa de pagamento atual, ex.: 0.90 = 90%
    duration_s: int     # prazo da entrada em segundos, ex.: 120 ou 300


@dataclass
class Vote:
    agent_name: str
    approve: bool
    confidence: float   # 0.0 a 1.0
    rationale: str      # justificativa curta, registrada no journal


@dataclass
class Decision:
    candidate: Candidate
    votes: list[Vote] = field(default_factory=list)
    approved: bool = False
    stake: float = 0.0
    reasons: list[str] = field(default_factory=list)  # inclui vetos do risco


@dataclass
class Order:
    decision: Decision
    contract_id: int | None = None
    buy_price: float = 0.0
    epoch_open: int = 0
    duration_s: int = 0


@dataclass
class Result:
    order: Order
    epoch_close: int = 0
    profit: float = 0.0
    won: bool = False
