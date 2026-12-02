"""Ciclo paper por preço (tarefa 141): decisão simulada -> reconciliação -> memória/placar.

Fecha o ciclo de simulação contínua em R_100/60s SEM nenhuma chamada à Deriv e
SEM ordem alguma: cada decisão aprovada do orquestrador vira uma posição paper
e cada voto de agente vira uma linha de memória com escopo `paper_price_proxy`.
A ENTRADA é o primeiro tick ESTRITAMENTE POSTERIOR ao timestamp real da
decisão (nunca um tick passado: a decisão não finge existir antes de existir).
No vencimento, o reconciliador (tarefa 140) resolve pelo preço dos ticks
gravados, com latência rotulada, e o resultado alimenta a memória proxy e o
scorecard (tarefa 138) com o payout REAL registrado no momento da decisão.

ESCOPO SEPARADO, SEMPRE: provenance_class='paper_price_proxy'. Resultado por
preço NÃO é contrato demo confirmado e NUNCA passa por
memory_runtime.mark_verified_journal_outcomes (que exige evidência completa de
broker). Lições/reflexão continuam bloqueadas para este escopo; o que sai
daqui é evidência para scorecard sombra (proxy=True, calibrated=False).
"""
from __future__ import annotations

import json
import sqlite3
import time
from math import isfinite

from engine.agents.evidence_scorecard import ScoredDecision, score_decisions
from engine.agents.memory import AgentMemoryStore
from engine.agents.paper_reconciler import (
    PaperOutcome, PaperPosition, reconcile_many,
)
from engine.models import Vote

_SCHEMA = """
CREATE TABLE IF NOT EXISTS paper_positions (
    position_id TEXT PRIMARY KEY,
    symbol      TEXT NOT NULL,
    direction   TEXT NOT NULL,
    payout      REAL NOT NULL,
    decided_ts  INTEGER NOT NULL,
    entry_ts    INTEGER,
    entry_spot  REAL,
    duration_s  INTEGER NOT NULL,
    status      TEXT NOT NULL DEFAULT 'awaiting_entry',
    exit_ts     INTEGER,
    exit_spot   REAL,
    outcome     TEXT,
    latency_s   INTEGER,
    recorded_ts INTEGER
);
"""

PROVENANCE = "paper_price_proxy"
MAX_POSITIONS = 10_000


class PaperCycle:
    """Ponte aditiva entre orquestrador, memória (escopo proxy) e scorecard."""

    def __init__(self, conn: sqlite3.Connection, *, clock=time.time) -> None:
        self.conn = conn
        self.clock = clock
        self.conn.executescript(_SCHEMA)
        self.conn.commit()
        self.memory = AgentMemoryStore(conn, clock=clock)

    @staticmethod
    def scope(*, symbol: str, duration_s: int, registered_ts: int) -> str:
        """Escopo explícito do registro: produto, ambiente paper, origem proxy
        e o horário REAL em que o registro foi gerado (defesa contra
        registros que fingem ter existido antes)."""
        return json.dumps({
            "broker": "deriv",
            "asset_class": "synthetic_index",
            "product": "options_rise_fall",
            "symbol": symbol,
            "environment": "paper",
            "duration_s": int(duration_s),
            "provenance_class": PROVENANCE,
            "registered_ts": int(registered_ts),
        }, sort_keys=True)

    def record_decision(self, *, signal_id: str, symbol: str, direction: str,
                        regime: str, duration_s: int, payout: float,
                        votes: list[Vote],
                        decided_ts: int | None = None) -> bool:
        """Registra posição paper aguardando entrada + uma linha de memória
        por voto. decided_ts é o timestamp REAL da decisão (default: agora);
        a entrada será o primeiro tick posterior a ele. Idempotente."""
        decided_ts = int(decided_ts if decided_ts is not None else self.clock())
        if direction not in ("CALL", "PUT"):
            raise ValueError("direction deve ser CALL ou PUT")
        if not (0 < int(duration_s) <= 86_400):
            raise ValueError("duration_s fora dos limites")
        if not isfinite(payout) or not (0 < payout <= 5.0):
            raise ValueError("payout real obrigatório e plausível")
        if payout <= 1.0:
            # taxa (ex.: 0.95) NAO e aceita: convencao unica e payout
            # TOTAL; erro logado, nunca conversao silenciosa
            # (decisao do dono 2026-12-02 12:49)
            import logging
            logging.getLogger('odt.cadeia').error(
                'paper_cycle_payout_taxa_rejeitada payout=%r', payout)
            raise ValueError("payout deve ser TOTAL (>1), taxa rejeitada")
        if self.conn.execute("SELECT COUNT(*) FROM paper_positions").fetchone()[0] >= MAX_POSITIONS:
            raise RuntimeError("limite de posições paper atingido")
        try:
            self.conn.execute(
                "INSERT INTO paper_positions (position_id, symbol, direction, payout,"
                " decided_ts, duration_s) VALUES (?,?,?,?,?,?)",
                (signal_id, symbol, direction, float(payout), decided_ts,
                 int(duration_s)))
        except sqlite3.IntegrityError:
            return False  # já registrada
        scope = self.scope(symbol=symbol, duration_s=duration_s,
                           registered_ts=int(self.clock()))
        for v in votes:
            self.memory.store_decision(
                signal_id=f"{signal_id}#{v.agent_name}", symbol=symbol,
                direction=direction, regime=regime, vote=v,
                decided_ts=decided_ts, scope=scope)
        self.conn.commit()
        return True

    def _spot_at(self, symbol: str, earliest: int, latest: int):
        row = self.conn.execute(
            "SELECT epoch, quote FROM ticks WHERE symbol=? AND epoch BETWEEN ? AND ?"
            " ORDER BY epoch LIMIT 1", (symbol, earliest, min(latest, int(self.clock())))).fetchone()
        return (int(row[0]), float(row[1])) if row else None

    def _fill_entries(self) -> None:
        """Entrada = primeiro tick ESTRITAMENTE posterior à decisão."""
        rows = self.conn.execute(
            "SELECT position_id, symbol, decided_ts FROM paper_positions"
            " WHERE status='awaiting_entry' LIMIT 1000").fetchall()
        for position_id, symbol, decided_ts in rows:
            hit = self._spot_at(symbol, decided_ts + 1, min(decided_ts + 5, int(self.clock())))
            if hit is not None:
                self.conn.execute(
                    "UPDATE paper_positions SET entry_ts=?, entry_spot=?,"
                    " status='pending' WHERE position_id=?",
                    (hit[0], hit[1], position_id))

    def on_new_prices(self, *, tolerance_s: int = 5) -> list[PaperOutcome]:
        """Preenche entradas pendentes e tenta fechar posições vencidas com
        os ticks já gravados. Marca o resultado em TODAS as linhas de memória
        proxy do sinal (uma por voto) e atualiza a posição."""
        self._fill_entries()
        rows = self.conn.execute(
            "SELECT position_id, symbol, direction, entry_ts, entry_spot, duration_s"
            " FROM paper_positions WHERE status='pending' LIMIT 1000").fetchall()
        positions = [PaperPosition(*r) for r in rows]
        outcomes, _pending = reconcile_many(positions, self._spot_at,
                                            tolerance_s=tolerance_s)
        for out in outcomes:
            self.conn.execute(
                "UPDATE paper_positions SET status='resolved', exit_ts=?, exit_spot=?,"
                " outcome=?, latency_s=?, recorded_ts=? WHERE position_id=?",
                (out.exit_ts, out.exit_spot, out.outcome, out.latency_s,
                 int(self.clock()), out.position_id))
            if out.outcome in ("win", "loss"):
                pending = self.conn.execute(
                    "SELECT signal_id FROM agent_memory WHERE substr(signal_id,1,instr(signal_id,'#')-1)=?"
                    " AND status='pending' AND outcome IS NULL",
                    (out.position_id,)).fetchall()
                for (sid,) in pending:
                    self.memory.mark_outcome(sid, out.outcome, resolved_ts=out.exit_ts)
        self.conn.commit()
        return outcomes

    def scored_decisions(self) -> list[ScoredDecision]:
        """Evidência proxy com resultado, para o scorecard.

        payout vem do registrado na decisão (join com paper_positions) — nunca
        inventado; linha sem payout ou sem registered_ts não entra (fail
        closed). generated_ts inclui o horário real da gravação do resultado."""
        rows = self.conn.execute(
            "SELECT m.signal_id, m.symbol, m.direction, m.vote_agent,"
            " m.vote_approve, m.outcome, m.decided_ts, m.resolved_ts, m.scope,"
            " p.payout, p.recorded_ts FROM agent_memory m"
            " JOIN paper_positions p ON substr(m.signal_id,1,instr(m.signal_id,'#')-1)=p.position_id"
            " WHERE m.outcome IN ('win','loss')"
            " AND m.scope LIKE ?", ('%"provenance_class": "paper_price_proxy"%',)
        ).fetchall()
        decisions = []
        for (sid, symbol, direction, agent, approve, outcome, decided,
             resolved, scope, payout, recorded) in rows:
            try:
                sc = json.loads(scope)
                duration_s = int(sc["duration_s"])
                broker = str(sc["broker"]); product = str(sc["product"])
                environment = str(sc["environment"]); provenance = str(sc["provenance_class"])
                generated = max(int(sc["registered_ts"]), int(recorded))
                payout = float(payout)
            except (ValueError, TypeError, KeyError):
                continue  # escopo/payout ilegível: fail closed, não entra
            decisions.append(ScoredDecision(
                agent=agent, symbol=symbol, direction=direction,
                duration_s=duration_s, broker=broker, product=product,
                environment=environment, provenance=provenance,
                approve=bool(approve), outcome=outcome,
                payout=payout, decided_ts=int(decided), resolved_ts=int(resolved),
                generated_ts=generated))
        return decisions

    def scorecard(self, *, as_of_ts: int | None = None):
        """Scorecard sombra sobre a evidência proxy (não move peso ativo)."""
        return score_decisions(self.scored_decisions(), as_of_ts=as_of_ts)
