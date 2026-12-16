"""P3 (fatia 1): consolidação diária versionada e point-in-time, SEM LLM.

Deriva estatísticas por escopo/dia a partir do ledger, nunca no lugar dele:
resumo não elimina fonte. Cada derivação carrega input_count, input_hash
(IDs + hashes + outcome conhecido), cutoff, available_at e versão do
software. Dado atrasado ou outcome corrigido gera NOVA versão; a anterior
fica para replay. Leitura point-in-time só vê versões com available_at <=
as_of. Denominadores explícitos; sem outcome = 'unavailable', nunca perda.
Sem rede, sem ordens, sem cross-asset automático (um scope_key por vez)."""
from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timezone

from engine.agents.memory_context import MemoryContextBuilder
from engine.agents.memory_ledger import MemoryLedger, normalize_scope_key, read_cut_ts

SOFTWARE_VERSION = "consolidation-8"
DAY_S = 86400

_DDL = """
CREATE TABLE IF NOT EXISTS memory_consolidations(
  derivation_id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  scope_key TEXT NOT NULL,
  period_start INTEGER NOT NULL,
  period_end INTEGER NOT NULL,
  version INTEGER NOT NULL,
  cutoff_ts INTEGER NOT NULL,
  available_at INTEGER NOT NULL,
  software_version TEXT NOT NULL,
  input_count INTEGER NOT NULL,
  input_hash TEXT NOT NULL,
  payload TEXT NOT NULL,
  UNIQUE(kind, scope_key, period_start, version));
CREATE TABLE IF NOT EXISTS memory_consolidation_inputs(
  derivation_id TEXT NOT NULL,
  decision_id TEXT NOT NULL,
  operation_id TEXT NOT NULL,
  payload_sha256 TEXT NOT NULL,
  captured_ts INTEGER NOT NULL,
  ingested_ts INTEGER NOT NULL,
  outcome_marker TEXT,
  PRIMARY KEY(derivation_id, decision_id));
CREATE INDEX IF NOT EXISTS ix_consol_lookup
  ON memory_consolidations(kind, scope_key, period_start, available_at);
"""


def _wilson(wins: int, n: int, z: float = 1.96):
    """Intervalo de Wilson 95%; None quando n=0 (nunca inventa)."""
    if n == 0:
        return None
    p = wins / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(max(0.0, c - h), 4), round(min(1.0, c + h), 4)]


def _breakdowns(conn, rows, per_op):
    """Contagens DESCRITIVAS por regime e por agente (não habilidade nem
    calibração). UMA decisão por operação (a mais antiga conhecida) e, nela,
    a ÚLTIMA rodada de cada agente. Regime ausente = 'unknown'. Por agente:
    aprovação/rejeição/abstenção e o outcome observado da operação; hit_rate
    indisponível sem previsão direcional explícita e versionada. Sem pesos."""
    first = {}
    for did, op_id, _sha_, cap, _ing in rows:
        if op_id not in first or (cap, did) < first[op_id][:2]:
            first[op_id] = (cap, did)
    by_regime: dict = {}
    by_agent: dict = {}
    digest = []
    for op_id, (_cap, did) in sorted(first.items()):
        payload = json.loads(conn.execute(
            "SELECT payload FROM decision_snapshots WHERE decision_id=?",
            (did,)).fetchone()[0])
        votes = conn.execute(
            "SELECT agent_id, round_id, vote FROM agent_votes"
            " WHERE decision_id=? ORDER BY agent_id, round_id",
            (did,)).fetchall()
        digest.append([did, [list(v) for v in votes]])
        out = per_op.get(op_id)
        won = None if out is None else out.get("won")
        reg = payload.get("regime")
        reg = reg if isinstance(reg, str) and reg else "unknown"
        r = by_regime.setdefault(reg, {"operations": 0, "wins": 0,
                                       "losses": 0, "unavailable": 0})
        r["operations"] += 1
        r["wins" if won is True else "losses" if won is False
          else "unavailable"] += 1
        last = {}
        for agent, rnd, vote in votes:  # última rodada de cada agente
            last[agent] = vote
        for agent, vote in last.items():
            a = by_agent.setdefault(agent, {
                "votes": 0, "approve": 0, "reject": 0,
                "abstain_or_invalid": 0, "shadow_votes": 0,
                "outcomes_when_approved": {"wins": 0, "losses": 0,
                                           "unavailable": 0},
                "outcomes_when_rejected": {"wins": 0, "losses": 0,
                                           "unavailable": 0},
                # sem previsão direcional explícita/versionada no voto
                # (approve != direção): acerto NÃO é calculável
                "hit_rate": None,
                "hit_rate_reason": "no_explicit_directional_prediction"})
            a["votes"] += 1
            try:
                v = json.loads(vote)
            except ValueError:
                v = {}
            if not isinstance(v, dict):
                v = {}
            if v.get("shadow") is True:
                a["shadow_votes"] += 1
            ap = v.get("approve")
            slot = ("approve" if ap is True else
                    "reject" if ap is False else None)
            if slot is None:
                a["abstain_or_invalid"] += 1
                continue
            a[slot] += 1
            # resultado OBSERVADO da operação, não acerto do agente
            a["outcomes_when_approved" if ap else "outcomes_when_rejected"][
                "wins" if won is True else "losses" if won is False
                else "unavailable"] += 1
    return ({"by_regime": by_regime, "by_agent": by_agent},
            digest)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


_KINDS = {"daily": "daily_stats", "weekly": "weekly_stats",
          "monthly": "monthly_stats"}


def _period_end(granularity: str, start: int) -> int:
    """Fim do período UTC. Início precisa estar ALINHADO (dia 00:00 UTC;
    semana = segunda 00:00 UTC; mês = dia 1 00:00 UTC): sem ambiguidade."""
    dt = datetime.fromtimestamp(start, tz=timezone.utc)
    if start % DAY_S != 0:
        raise ValueError("period_start deve ser 00:00 UTC")
    if granularity == "daily":
        return start + DAY_S
    if granularity == "weekly":
        if dt.weekday() != 0:
            raise ValueError("semana começa na segunda UTC")
        return start + 7 * DAY_S
    if granularity == "monthly":
        if dt.day != 1:
            raise ValueError("mês começa no dia 1 UTC")
        y, m = (dt.year + 1, 1) if dt.month == 12 else (dt.year, dt.month + 1)
        return int(datetime(y, m, 1, tzinfo=timezone.utc).timestamp())
    raise ValueError("granularidade desconhecida")


def consolidate_daily(ledger, *, scope, period_start, cutoff_ts=None,
                      account_ref=None, cross_account=False):
    return consolidate_period(ledger, "daily", scope=scope,
                              period_start=period_start, cutoff_ts=cutoff_ts,
                              account_ref=account_ref,
                              cross_account=cross_account)


MAX_ESCOPOS_DIA = 512


def consolidate_day_scopes(ledger, *, period_start, cutoff_ts=None,
                           account_ref=None, cross_account=False) -> dict:
    """Chamador de producao (issue 342): consolida o dia UTC de TODOS os
    escopos com decisao capturada no periodo, um scope_key por vez (sem
    cross-asset). Ligado de fabrica pelo ciclo noturno; estatistica
    DESCRITIVA, nunca gate por taxa de acerto nem entrada de peso. Sem
    particao declarada nao grava nada (fail-closed explicito). Falha num
    escopo conta em erros e nao derruba os demais nem o chamador."""
    label = MemoryContextBuilder(
        ledger, account_ref=account_ref,
        cross_account=cross_account).partition_label()
    if label is None:
        return {"status": "sem_particao", "escopos": 0, "criadas": 0,
                "existentes": 0, "erros": 0, "truncados": 0}
    start = int(period_start)
    end = _period_end("daily", start)
    cutoff = int(cutoff_ts if cutoff_ts is not None else ledger.clock())
    conn = ledger.conn
    if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table'"
            " AND name='decision_snapshots'").fetchone() is None:
        return {"status": "sem_ledger", "escopos": 0, "criadas": 0,
                "existentes": 0, "erros": 0, "truncados": 0}
    rows = conn.execute(
        "SELECT DISTINCT scope_key FROM decision_snapshots"
        " WHERE captured_ts>=? AND captured_ts<? ORDER BY scope_key"
        " LIMIT ?", (start, end, MAX_ESCOPOS_DIA + 1)).fetchall()
    truncados = max(0, len(rows) - MAX_ESCOPOS_DIA)
    criadas = existentes = erros = 0
    for (scope_key,) in rows[:MAX_ESCOPOS_DIA]:
        try:
            scope = json.loads(scope_key)
            if not isinstance(scope, dict) \
                    or normalize_scope_key(scope) != scope_key:
                raise ValueError("scope_key_invalida")
            result = consolidate_daily(
                ledger, scope=scope, period_start=start, cutoff_ts=cutoff,
                account_ref=account_ref, cross_account=cross_account)
        except Exception:
            erros += 1
            continue
        if result.get("created"):
            criadas += 1
        else:
            existentes += 1
    return {"status": "ok", "escopos": min(len(rows), MAX_ESCOPOS_DIA),
            "criadas": criadas, "existentes": existentes, "erros": erros,
            "truncados": truncados}


def daily_stats_as_of(ledger, *, scope, period_start, as_of,
                      account_ref=None, cross_account=False):
    return stats_as_of(ledger, "daily", scope=scope,
                       period_start=period_start, as_of=as_of,
                       account_ref=account_ref, cross_account=cross_account)


def _partition_key(ledger, scope: dict, account_ref, cross_account) -> str:
    """Identidade da derivação = escopo + partição de conta. Sem partição
    declarada: erro (account_partition_required), nunca conta implícita."""
    label = MemoryContextBuilder(ledger, account_ref=account_ref,
                                 cross_account=cross_account).partition_label()
    if label is None:
        raise ValueError("account_partition_required")
    return f"{normalize_scope_key(scope)}|{label}"


def consolidate_period(ledger: MemoryLedger, granularity: str, *, scope: dict,
                       period_start: int,
                       cutoff_ts: int | None = None,
                       account_ref=None,
                       cross_account: bool = False) -> dict:
    """Consolida o dia [period_start, period_start+86400) do escopo, só com o
    que era conhecido em cutoff_ts (captured E ingested <= cutoff). Idempotente
    por input_hash; mudança de insumo = versão nova, anterior preservada."""
    conn = ledger.conn
    conn.executescript(_DDL)
    scope_key = _partition_key(ledger, scope, account_ref, cross_account)
    base_scope_key = normalize_scope_key(scope)
    start = int(period_start)
    end = _period_end(granularity, start)
    kind = _KINDS[granularity]
    cutoff = int(cutoff_ts if cutoff_ts is not None else ledger.clock())
    builder = MemoryContextBuilder(ledger, account_ref=account_ref,
                                   cross_account=cross_account)
    clause, cparams = builder._acct_clause(cutoff)
    cut0 = read_cut_ts(conn)
    rows = conn.execute(
        "SELECT decision_id, operation_id, payload_sha256, captured_ts,"
        " ingested_ts FROM decision_snapshots"
        " WHERE scope_key=? AND captured_ts>=? AND captured_ts<? AND captured_ts<=?"
        " AND ingested_ts<=? AND ingested_ts>?" + clause + " ORDER BY decision_id",
        (base_scope_key, start, end, cutoff, cutoff, cut0) + cparams).fetchall()
    in_scope_total = conn.execute(
        "SELECT COUNT(*) FROM decision_snapshots"
        " WHERE scope_key=? AND captured_ts>=? AND captured_ts<? AND captured_ts<=?"
        " AND ingested_ts<=? AND ingested_ts>?",
        (base_scope_key, start, end, cutoff, cutoff, cut0)).fetchone()[0]
    # UMA verdade por operação (re-análise não infla a amostra): denominador
    # = operações distintas com outcome conhecido, como no builder
    per_op = {}
    inputs = []
    for did, op_id, sha, cap, ing in rows:
        if op_id not in per_op:
            out = builder._latest_outcome(op_id, cutoff)
            per_op[op_id] = out
        out = per_op[op_id]
        marker = (None if out is None else
                  [out.get("evidence"), out.get("won"), out.get("epoch_close"),
                   out.get("profit"), out.get("currency")])
        inputs.append([did, op_id, sha, cap, ing, marker])
    wins = sum(1 for o in per_op.values() if o is not None and o.get("won") is True)
    losses = sum(1 for o in per_op.values() if o is not None and o.get("won") is False)
    unavailable = sum(1 for o in per_op.values() if o is None)
    settled = wins + losses
    # PnL só com profit REAL persistido na prova; ausente = desconhecido,
    # nunca 0. Drawdown máximo sobre a sequência temporal dos conhecidos.
    # moeda única: profits em moedas diferentes ou sem moeda na prova não se
    # somam (unknown). Só entra profit verificado pela PROVA.
    cand = []
    for op_id, o in per_op.items():
        if o is not None and o.get("profit") is not None \
                and isinstance(o.get("currency"), str):
            cand.append((o.get("epoch_close") or 0, op_id, float(o["profit"]),
                         o["currency"]))
    pnl = None
    if cand:
        by_cur: dict = {}
        for epoch, _op, pr, cur in sorted(cand):
            by_cur.setdefault(cur, []).append(pr)
        unknown = settled - len(cand)
        groups = {}
        for cur, prs in sorted(by_cur.items()):
            cum = peak = dd = 0.0
            for pr in prs:
                cum += pr
                peak = max(peak, cum)
                dd = max(dd, peak - cum)
            groups[cur] = {"sum": round(cum, 6), "known": len(prs),
                           "max_drawdown": round(dd, 6),
                           # drawdown só da sequência conhecida
                           "drawdown_partial": unknown > 0}
        pnl = {"by_currency": groups, "known": len(cand),
               "unknown": unknown, "complete": unknown == 0}
    breakdowns, bd_digest = _breakdowns(conn, rows, per_op)
    input_hash = _sha(json.dumps([SOFTWARE_VERSION, inputs, bd_digest],
                                 sort_keys=True,
                                 separators=(",", ":")))
    stats = {
        "decisions": len(rows), "operations": len(per_op), "settled": settled,
        "wins": wins, "losses": losses, "unavailable": unavailable,
        "win_rate": round(wins / settled, 4) if settled else None,
        "win_rate_denominator": settled,
        "win_rate_ci95": _wilson(wins, settled),
        "pnl": pnl,
        "by_regime": breakdowns["by_regime"],
        "by_agent": breakdowns["by_agent"],
    }
    manifest = {
        "count": len(rows), "operations": len(per_op), "input_hash": input_hash,
        "min_captured_ts": min((r[3] for r in rows), default=None),
        "max_captured_ts": max((r[3] for r in rows), default=None),
        "min_ingested_ts": min((r[4] for r in rows), default=None),
        "max_ingested_ts": max((r[4] for r in rows), default=None),
        "first_id": rows[0][0] if rows else None,
        "last_id": rows[-1][0] if rows else None,
        "inputs_table": "memory_consolidation_inputs",
        "partition": builder.partition_label(),
        # decisões do escopo/período fora da partição (outra conta ou
        # legacy_unbound): contadas, nunca misturadas
        "excluded_by_partition": int(in_scope_total) - len(rows),
    }
    with ledger._atomic():
        # replay idêntico (mesmo hash + software) de QUALQUER versão devolve
        # a existente; hash inclui SOFTWARE_VERSION, então upgrade de
        # algoritmo gera derivação nova
        same = conn.execute(
            "SELECT derivation_id, version FROM memory_consolidations"
            " WHERE kind=? AND scope_key=? AND period_start=?"
            " AND input_hash=? AND software_version=?",
            (kind, scope_key, start, input_hash, SOFTWARE_VERSION)).fetchone()
        if same is not None:
            return {"derivation_id": same[0], "version": same[1],
                    "created": False}
        prev = conn.execute(
            "SELECT version, cutoff_ts FROM memory_consolidations"
            " WHERE kind=? AND scope_key=? AND period_start=?"
            " ORDER BY version DESC LIMIT 1", (kind, scope_key, start)).fetchone()
        if prev is not None and cutoff < prev[1]:
            # replay histórico divergente NÃO vira verdade atual
            return {"derivation_id": None, "version": prev[0],
                    "created": False, "reason": "historical_replay_not_current"}
        version = (prev[0] if prev else 0) + 1
        did = _sha(f"deriv:{kind}|{scope_key}|{start}|{version}")[:24]
        payload = json.dumps({"stats": stats, "manifest": manifest},
                             sort_keys=True, separators=(",", ":"))
        conn.execute(
            "INSERT INTO memory_consolidations(derivation_id, kind, scope_key,"
            " period_start, period_end, version, cutoff_ts, available_at,"
            " software_version, input_count, input_hash, payload)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (did, kind, scope_key, start, end, version, cutoff,
             int(ledger.clock()), SOFTWARE_VERSION, len(rows), input_hash,
             payload))
        conn.executemany(
            "INSERT INTO memory_consolidation_inputs(derivation_id, decision_id,"
            " operation_id, payload_sha256, captured_ts, ingested_ts,"
            " outcome_marker) VALUES(?,?,?,?,?,?,?)",
            [(did, i[0], i[1], i[2], i[3], i[4],
              json.dumps(i[5], separators=(",", ":"))) for i in inputs])
    return {"derivation_id": did, "version": version, "created": True}


def stats_as_of(ledger: MemoryLedger, granularity: str, *, scope: dict,
                period_start: int, as_of: int, account_ref=None,
                cross_account: bool = False) -> dict | None:
    """Última versão CONHECIDA em as_of (available_at<=as_of e cutoff<=as_of).
    Sem versão disponível: None (indisponível), nunca a versão futura."""
    conn = ledger.conn
    conn.executescript(_DDL)
    row = conn.execute(
        "SELECT version, cutoff_ts, available_at, software_version,"
        " input_count, input_hash, payload FROM memory_consolidations"
        " WHERE kind=? AND scope_key=? AND period_start=?"
        " AND available_at<=? AND cutoff_ts<=?"
        " ORDER BY version DESC LIMIT 1",
        (_KINDS[granularity],
         _partition_key(ledger, scope, account_ref, cross_account),
         int(period_start), int(as_of), int(as_of))).fetchone()
    if row is None:
        return None
    body = json.loads(row[6])
    return {"version": row[0], "cutoff_ts": row[1], "available_at": row[2],
            "software_version": row[3], "input_count": row[4],
            "input_hash": row[5], **body}
