"""Placar dos agentes: peso pelo acerto, medido também por cenário."""
from __future__ import annotations

from dataclasses import dataclass, asdict
import json
import time

from engine.data.falha_memoria import registra_falha
from engine.models import Regime
from engine.ops.cut_epoch import read_cut_signal_id
from engine.storage.db import log_journal

MIN_WEIGHT = 0.1
MAX_WEIGHT = 1.0
PROMOTION_MIN_ACCURACY = 0.55
DEMOTION_MAX_ACCURACY = 0.50
PROMOTION_MIN_VOTES = 30


@dataclass(frozen=True)
class EvaluationScope:
    """Identity of confirmed contract evidence. Never inferred for legacy rows."""
    broker: str
    asset_class: str
    product: str
    contract_family: str
    symbol: str
    environment: str
    duration_s: int = 60

    def __post_init__(self):
        if not all(isinstance(v, str) and v.strip() == v and v for k, v in asdict(self).items() if k != "duration_s"):
            raise ValueError("scope fields must be nonempty explicit strings")
        if type(self.duration_s) is not int or self.duration_s <= 0:
            raise ValueError("explicit positive duration seconds required")
        if self.environment != "demo":
            raise ValueError("only confirmed demo contract evidence can affect this scoreboard")

    def as_dict(self):
        return asdict(self)


class Scoreboard:
    """Placar por agente e regime; agentes novos começam com peso neutro."""

    def __init__(self, conn, *, scope: EvaluationScope | None = None) -> None:  # conn: sqlite3.Connection
        self.conn = conn
        self.scope = scope
        self._cut = read_cut_signal_id(conn)

    def weight(self, agent_name: str, regime: Regime) -> float:
        """Calcula o peso apenas com votos ligados a resultados persistidos e válidos."""
        eligible, correct, accuracy = self.accuracy_stats(agent_name, regime)
        if not eligible:
            return MIN_WEIGHT
        return max(MIN_WEIGHT, min(MAX_WEIGHT,
                                   MIN_WEIGHT + (MAX_WEIGHT - MIN_WEIGHT) * accuracy))

    def accuracy_stats(self, agent_name: str, regime: Regime) -> tuple[int, int, float]:
        """Retorna apenas acurácia de pares voto/ordem comprovados no journal."""
        regime_value = regime.value if isinstance(regime, Regime) else str(regime)
        import sqlite3 as _sqlite3
        try:
            rows = self.conn.execute(
                """SELECT v.id AS vote_id, v.approve, s.regime, o.id AS order_id,
                          o.contract_id, o.status, s.symbol,
                          d.duration_s AS decision_duration_s, o.duration_s AS order_duration_s
                   FROM votes v
                   JOIN signals s ON s.id = v.signal_id
                   JOIN decisions d ON d.signal_id = s.id
                   JOIN orders o ON o.decision_id = d.id
                   WHERE v.agent_name = ? AND s.regime = ? AND s.id > ?
                     AND o.status IN ('won', 'lost') AND o.contract_id IS NOT NULL
                   ORDER BY o.id, v.id""",
                (agent_name, regime_value, self._cut),
            ).fetchall()

            # O último resultado journalizado é a evidência vigente de cada contrato.
            result_rows = self.conn.execute(
                "SELECT id, payload FROM journal WHERE kind = 'result' ORDER BY id"
            ).fetchall()
        except _sqlite3.OperationalError:
            # Banco parcial (sem tabelas de evidência): peso neutro mínimo.
            return 0, 0, 0.0
        latest_results = {}
        for row in result_rows:
            try:
                payload = json.loads(row["payload"])
                contract_id = payload.get("contract_id")
                won = payload.get("won")
                if contract_id is None:
                    continue
                latest_results[int(contract_id)] = (
                    int(row["id"]), won if isinstance(won, bool) else None, payload.get("evaluation_scope")
                )
            except (TypeError, ValueError, json.JSONDecodeError, AttributeError) as exc:
                registra_falha('scoreboard_linha', exc)
                continue

        eligible = set()
        correct = 0
        for row in rows:
            if self.scope is not None and (row["decision_duration_s"] != self.scope.duration_s or row["order_duration_s"] != self.scope.duration_s):
                continue
            contract_id = int(row["contract_id"])
            result = latest_results.get(contract_id)
            if result is None or result[1] is None:
                continue
            if self.scope is not None and (row["symbol"] != self.scope.symbol or result[2] != self.scope.as_dict()):
                continue
            won = result[1]
            if (row["status"] == "won") != won:
                continue
            pair = (int(row["order_id"]), int(row["vote_id"]))
            if pair in eligible:
                continue
            eligible.add(pair)
            correct += int(bool(row["approve"]) == won)

        count = len(eligible)
        return count, correct, correct / count if count else 0.0

    def accuracy_stats_window(self, agent_name: str, regime: Regime, days: int) -> tuple[int, int, float]:
        """Retorna acurácia comprovada usando epoch_close dentro dos últimos dias."""
        if isinstance(days, bool) or not isinstance(days, int) or days <= 0:
            raise ValueError("days deve ser um inteiro positivo")
        regime_value = regime.value if isinstance(regime, Regime) else str(regime)
        import sqlite3 as _sqlite3
        try:
            rows = self.conn.execute(
                """SELECT v.id AS vote_id, v.approve, o.id AS order_id,
                          o.contract_id, o.status, s.symbol,
                          d.duration_s AS decision_duration_s, o.duration_s AS order_duration_s
                   FROM votes v
                   JOIN signals s ON s.id = v.signal_id
                   JOIN decisions d ON d.signal_id = s.id
                   JOIN orders o ON o.decision_id = d.id
                   WHERE v.agent_name = ? AND s.regime = ? AND s.id > ?
                     AND o.status IN ('won', 'lost') AND o.contract_id IS NOT NULL
                   ORDER BY o.id, v.id""",
                (agent_name, regime_value, self._cut),
            ).fetchall()
            result_rows = self.conn.execute(
                "SELECT id, payload FROM journal WHERE kind = 'result' ORDER BY id"
            ).fetchall()
        except _sqlite3.OperationalError as exc:
            if "no such table" in str(exc).lower() or "no such column" in str(exc).lower():
                return 0, 0, 0.0
            raise

        # Registrar inclusive resultados inválidos mais recentes: eles invalidam
        # evidência antiga do mesmo contrato em vez de ressuscitá-la.
        latest_results = {}
        for row in result_rows:
            try:
                payload = json.loads(row["payload"])
                if not isinstance(payload, dict) or payload.get("contract_id") is None:
                    continue
                contract_id = int(payload["contract_id"])
                won = payload.get("won")
                close = payload.get("epoch_close")
                valid_close = isinstance(close, int) and not isinstance(close, bool)
                latest_results[contract_id] = (
                    won if isinstance(won, bool) else None,
                    close if valid_close else None, payload.get("evaluation_scope"),
                )
            except (TypeError, ValueError, json.JSONDecodeError, AttributeError) as exc:
                registra_falha('scoreboard_linha', exc)
                continue

        now = time.time()
        lower_bound = now - days * 86400
        eligible = set()
        correct = 0
        for row in rows:
            if self.scope is not None and (row["decision_duration_s"] != self.scope.duration_s or row["order_duration_s"] != self.scope.duration_s):
                continue
            contract_id = int(row["contract_id"])
            result = latest_results.get(contract_id)
            if result is None:
                continue
            won, epoch_close, evidence_scope = result
            if self.scope is not None and (row["symbol"] != self.scope.symbol or evidence_scope != self.scope.as_dict()):
                continue
            if won is None or epoch_close is None or not lower_bound <= epoch_close < now:
                continue
            if (row["status"] == "won") != won:
                continue
            pair = (int(row["order_id"]), int(row["vote_id"]))
            if pair in eligible:
                continue
            eligible.add(pair)
            correct += int(bool(row["approve"]) == won)
        count = len(eligible)
        return count, correct, correct / count if count else 0.0

    def promotion_status(self, agent_name: str, regime: Regime) -> dict:
        regime_value = regime.value if isinstance(regime, Regime) else str(regime)
        active = False
        try:
            rows = self.conn.execute(
                "SELECT kind, payload FROM journal WHERE kind IN ('promotion', 'demotion') ORDER BY id DESC"
            ).fetchall()
        except Exception as exc:
            import sqlite3
            if not isinstance(exc, sqlite3.OperationalError):
                raise
            rows = []
        for row in rows:
            try:
                payload = json.loads(row["payload"])
                if self.scope is not None and payload.get("evaluation_scope") != self.scope.as_dict():
                    continue
                if payload.get("agent_name") == agent_name and payload.get("regime") == regime_value:
                    active = row["kind"] == "promotion"
                    break
            except (TypeError, ValueError, json.JSONDecodeError, AttributeError) as exc:
                registra_falha('scoreboard_linha', exc)
                continue
        eligible, correct, accuracy = self.accuracy_stats(agent_name, regime)
        return {"agent_name": agent_name, "regime": regime_value, "active": active,
                "eligible": eligible, "correct": correct, "accuracy": accuracy}

    def is_active(self, agent_name: str, regime: Regime) -> bool:
        status = self.promotion_status(agent_name, regime)
        eligible, accuracy = status["eligible"], status["accuracy"]
        active = status["active"]
        if not active and eligible >= PROMOTION_MIN_VOTES and accuracy >= PROMOTION_MIN_ACCURACY:
            kind, active = "promotion", True
        elif active and accuracy < DEMOTION_MAX_ACCURACY:
            kind, active = "demotion", False
        else:
            return active
        payload = {"agent_name": agent_name, "regime": status["regime"],
                   "eligible": eligible, "correct": status["correct"], "accuracy": accuracy}
        if self.scope is not None:
            payload["evaluation_scope"] = self.scope.as_dict()
        log_journal(self.conn, kind, payload)
        return active

    def record_outcome(self, agent_name: str, regime: Regime, agent_was_right: bool) -> None:
        """Atualiza o placar após o resultado de uma operação."""
        regime_value = regime.value if isinstance(regime, Regime) else str(regime)
        wins, losses = (1, 0) if agent_was_right else (0, 1)
        self.conn.execute(
            """INSERT INTO agent_scores (agent_name, regime, wins, losses) VALUES (?, ?, ?, ?)
               ON CONFLICT(agent_name, regime) DO UPDATE SET
                 wins = wins + excluded.wins, losses = losses + excluded.losses""",
            (agent_name, regime_value, wins, losses),
        )
        self.conn.commit()
