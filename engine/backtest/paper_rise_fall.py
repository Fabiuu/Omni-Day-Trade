"""Offline-only semantic Rise/Fall paper ledger. No API, orders or calibration.

The nominal stake is not a verified contract minimum. Exact expiry-spot evidence
is mandatory: minute OHLC is not silently substituted for a contract exit tick.
"""
from dataclasses import dataclass
from typing import ClassVar
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import math


@dataclass(frozen=True)
class PaperConfig:
    symbol: str = "R_100"
    duration_s: int = 60
    nominal_stake_usd: Decimal = Decimal("1.00")

    # Perfil contract120: durações suportadas explicitamente; outra duração
    # exige perfil autorizado separado. Resultados 60s não são reetiquetados.
    SUPPORTED_DURATIONS: ClassVar[tuple] = (60, 120)

    def __post_init__(self):
        if self.symbol != "R_100" or type(self.duration_s) is not int or self.duration_s not in self.SUPPORTED_DURATIONS:
            raise ValueError("paper scope is R_100, 60 or 120 seconds")
        if not isinstance(self.nominal_stake_usd, Decimal) or not self.nominal_stake_usd.is_finite() or self.nominal_stake_usd <= 0:
            raise ValueError("nominal paper stake must be a finite positive Decimal")

    @property
    def execution_profile(self) -> str:
        return f"deriv_demo_rise_fall_{self.duration_s}_v1"


def _utc(value):
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("explicit timezone required")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True)
class MarketSpot:
    symbol: str
    at: datetime
    price: float
    source_ref: str

    def __post_init__(self):
        if self.symbol != "R_100":
            raise ValueError("wrong paper symbol")
        _utc(self.at)
        if isinstance(self.price, bool) or not isinstance(self.price, (int, float)) or self.price <= 0 or self.price > 1e308 or not math.isfinite(self.price):
            raise ValueError("spot must be finite and positive")
        if not isinstance(self.source_ref, str) or not self.source_ref.strip():
            raise ValueError("market evidence reference required")


@dataclass(frozen=True)
class PaperEntry:
    config: PaperConfig
    direction: str
    decision_at: datetime
    entry: MarketSpot
    decision_ref: str
    allow_equals: bool = False

    def __post_init__(self):
        if not isinstance(self.config, PaperConfig) or not isinstance(self.entry, MarketSpot):
            raise ValueError("validated config and spot required")
        if self.direction not in {"rise", "fall"} or type(self.allow_equals) is not bool:
            raise ValueError("semantic rise/fall and explicit equals flag required")
        if _utc(self.decision_at) >= _utc(self.entry.at):
            raise ValueError("decision must be recorded strictly before entry evidence")
        if not isinstance(self.decision_ref, str) or not self.decision_ref.strip():
            raise ValueError("prior agent decision reference required")

    @property
    def expiry_at(self):
        return _utc(self.entry.at) + timedelta(seconds=self.config.duration_s)


def settle_paper(entry: PaperEntry, exit_spot: MarketSpot | None) -> dict:
    """Directional paper result only. Never profit, broker settlement or training.

    An exact expiry spot is intentionally required until a supported broker tick
    selection rule is verified. Missing/early/late evidence remains unavailable.
    """
    if not isinstance(entry, PaperEntry):
        raise ValueError("validated paper entry required")
    result = dict(environment="paper", broker="deriv", asset_class="synthetic_index",
                  product="options", contract_family="rise_fall", symbol="R_100",
                  duration_s=entry.config.duration_s, nominal_stake_usd=str(entry.config.nominal_stake_usd),
                  execution_profile=entry.config.execution_profile,
                  stake_minimum_verified=False, contract_availability_verified=False,
                  decision_ref=entry.decision_ref, decision_at=_utc(entry.decision_at).isoformat(),
                  direction=entry.direction, allow_equals=entry.allow_equals,
                  entry_at=_utc(entry.entry.at).isoformat(), entry_price=entry.entry.price,
                  entry_source=entry.entry.source_ref, expiry_at=entry.expiry_at.isoformat(),
                  status="unavailable", won=None, payout=None, profit=None,
                  calibrated=False, broker_settlement_verified=False,
                  reason="exact_expiry_spot_required")
    if exit_spot is None:
        return result
    if not isinstance(exit_spot, MarketSpot):
        raise ValueError("validated exit spot required")
    if _utc(exit_spot.at) != entry.expiry_at:
        result["reason"] = "exit_timestamp_mismatch"
        return result
    difference = exit_spot.price - entry.entry.price
    won = difference > 0 if entry.direction == "rise" else difference < 0
    if difference == 0:
        won = entry.allow_equals
    result.update(status="evaluated_paper", won=won, reason="semantic_direction_only",
                  exit_at=_utc(exit_spot.at).isoformat(), exit_price=exit_spot.price,
                  exit_source=exit_spot.source_ref)
    return result
