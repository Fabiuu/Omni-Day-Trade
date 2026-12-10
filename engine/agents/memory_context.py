"""P2: MemoryContextBuilder determinístico — pacote de memória por papel.

DEFAULT-ON: o orquestrador injeta o pacote no contexto de CADA agente no
caminho normal (não é research opt-in). Ablação existe só para comparador
offline A/B, nunca na configuração normal.

Garantias:
- determinístico: SQL + ranking reproduzível (captured_ts DESC, id DESC),
  sem vetor nem serviço externo;
- anti-futuro DUPLO: só registros com captured_ts <= as_of E
  ingested_ts <= as_of (o que chegou depois do as_of NUNCA aparece);
- escopo normalizado estrito;
- bounded com JSON SEMPRE VÁLIDO: o builder reduz campos em ordem definida
  até a serialização caber no orçamento do papel — ninguém corta char cru;
- outcome REAL: vem de evento de settlement ligado à operação
  (trade_events kind=operation_outcome), nunca do snapshot congelado;
  ausente = "indisponível", nunca zero;
- estatísticas longitudinais agregam TODO o escopo (não só os recentes);
- recibo por pacote (retrieval_receipts): IDs, filtros, ranking, omissões,
  cobertura, hash e orçamento;
- conteúdo é DADO para o prompt (JSON escapado sob guard), NUNCA instrução.
"""
from __future__ import annotations

import json
import math

from engine.agents.memory_ledger import (MemoryLedger, _sha, normalize_scope_key,
                                       read_cut_ts)
from engine.data.forbidden_origin import is_forbidden

ROLE_BUDGETS = {
    "favor": 2400,
    "contra": 2400,
    "synthesis": 2400,
    "multiround_debate": 2400,
    "risk_debate": 1600,
}
DEFAULT_BUDGET = 1200
MAX_SNAPSHOTS = 5
MAX_CONSOL = {"daily_stats": 2, "weekly_stats": 1, "monthly_stats": 1}
MAX_BREAKDOWN_KEYS = 6


def _role_key(role: str) -> str:
    """'shadow:synthesis' -> 'synthesis': o orçamento é do PAPEL real."""
    return str(role).split(":")[-1][:60]


def _finite_number(v):
    """Número finito não-bool ou None (bool/NaN/Inf/str não são profit)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v) if math.isfinite(v) else None


class MemoryContextBuilder:
    """Leitura SEMPRE particionada por conta: `account_ref` (partição da
    sessão autenticada) OU `cross_account=True` (modalidade separada e
    DECLARADA, rotulada acct:* no recibo). Sem nenhum dos dois, nada é
    elegível (account_partition_required), nunca preenchido com conta atual.
    Operação sem binding = legacy_unbound, fora de partição de conta."""

    def __init__(self, ledger: MemoryLedger, *, account_ref=None,
                 cross_account: bool = False) -> None:
        self.ledger = ledger
        self.conn = ledger.conn
        self._cross = bool(cross_account)
        self._acct = (None if account_ref in (None, "")
                      else ledger.account_pseudonym(account_ref))
        if self._cross and self._acct is not None:
            raise ValueError("partição OU cross_account, não os dois")

    def partition_label(self) -> str | None:
        if self._cross:
            return "acct:*"
        return None if self._acct is None else f"acct:{self._acct}"

    def _acct_clause(self, as_of: int):
        """SQL sobre decision_snapshots.operation_id: só operações COM binding
        conhecido (ingested<=as_of) à conta da partição."""
        if self._cross:
            return (" AND operation_id IN (SELECT operation_id FROM"
                    " operation_account_bindings WHERE ingested_ts<=?)",
                    (as_of,))
        if self._acct is None:
            return " AND 0", ()
        return (" AND operation_id IN (SELECT operation_id FROM"
                " operation_account_bindings WHERE account_pseudonym=?"
                " AND ingested_ts<=?)", (self._acct, as_of))

    def binding_status(self, operation_id: str, as_of: int):
        """(status, pseudônimo|None): ok | no_partition | unbound |
        binding_after_as_of | other_account. Cross-account: conta de cada
        operação, nunca ignorando o binding."""
        if not self._cross and self._acct is None:
            return "no_partition", None
        row = self.conn.execute(
            "SELECT account_pseudonym, ingested_ts FROM"
            " operation_account_bindings WHERE operation_id=?",
            (str(operation_id),)).fetchone()
        if row is None:
            return "unbound", None  # legacy_unbound
        if int(row[1]) > as_of:
            return "binding_after_as_of", None
        if not self._cross and row[0] != self._acct:
            return "other_account", None
        return "ok", row[0]

    def _bound_account(self, operation_id: str, as_of: int):
        """Pseudônimo da conta VALIDAMENTE vinculada (ingested<=as_of) ou
        None (ver binding_status)."""
        return self.binding_status(operation_id, as_of)[1]

    def _op_in_partition(self, operation_id: str, as_of: int) -> bool:
        return self._bound_account(operation_id, as_of) is not None

    def _latest_outcome(self, operation_id: str, as_of: int, *, with_receipt=False) -> dict | None:
        """ÚLTIMA revisão do outcome CONHECIDA no as_of (captured E ingested
        <= as_of — backdating de captured não expõe resultado futuro), com
        prova TAMBÉM conhecida no as_of e CONSISTENTE: won/epoch_close/
        profit iguais nos dois lados e signal_id da prova = operação.
        Divergência NUNCA vira verdade: outcome fica indisponível."""
        bound = self._bound_account(operation_id, as_of)
        if bound is None:
            return None  # legacy_unbound / outra conta / sem partição
        rows = self.conn.execute(
            "SELECT payload, ingested_ts FROM trade_events"
            " WHERE operation_id=? AND kind='operation_outcome'"
            " AND captured_ts<=? AND ingested_ts<=? AND ingested_ts>?"
            " ORDER BY captured_ts DESC, event_id DESC",
            (operation_id, as_of, as_of, read_cut_ts(self.conn))).fetchall()
        for payload, linked_at in rows:  # primeira com prova válida, mais recente
            try:
                out = json.loads(payload)
            except ValueError:
                continue
            evidence = out.get("evidence")
            if not evidence:
                continue
            proven = self.conn.execute(
                "SELECT payload, ingested_ts, account_pseudonym"
                " FROM verified_outcomes WHERE event_id=?",
                (str(evidence),)).fetchone()
            if proven is None or int(proven[1]) > as_of:
                continue  # prova desconhecida no as_of
            if proven[2] != bound:
                continue  # prova de OUTRA conta nunca satisfaz a operação
            try:
                proof = json.loads(proven[0])
            except ValueError:
                continue
            if proof.get("signal_id") != str(operation_id):
                continue  # prova sem identidade (None NÃO é igualdade) ou de OUTRA operação
            inconsistent = False
            # campos de FATO obrigatórios e iguais nos DOIS lados (missing
            # não é igualdade: ausente dos dois lados também reprova)
            neutral = out.get("result") == "TIE" or proof.get("result") == "TIE"
            if neutral and not (
                    out.get("result") == proof.get("result") == "TIE"
                    and "won" in out and "won" in proof
                    and out["won"] is None and proof["won"] is None
                    and _finite_number(out.get("profit")) == 0
                    and _finite_number(proof.get("profit")) == 0):
                continue
            required = (("epoch_close", int),) if neutral else (("won", bool), ("epoch_close", int))
            for key, typ in required:
                if (not isinstance(out.get(key), typ)
                        or not isinstance(proof.get(key), typ)
                        or out[key] != proof[key]):
                    inconsistent = True
                    break
            # profit: a verdade financeira é da PROVA, nunca do link. Número
            # finito (não bool) presente na prova E igual no link = verificado;
            # ausente/inválido na prova = None (desconhecido) mesmo com número
            # no link; ambos finitos e divergentes = inconsistente.
            if inconsistent:
                continue
            vp = _finite_number(proof.get("profit"))
            lp = _finite_number(out.get("profit"))
            if vp is not None and lp is not None and vp != lp:
                continue
            out = dict(out)
            out["profit"] = vp if (vp is not None and lp == vp) else None
            cur = proof.get("currency")
            out["currency"] = cur if (isinstance(cur, str) and cur
                                      and out["profit"] is not None) else None
            if with_receipt:
                # Retorno financeiro exige stake e payout coincidentes com a prova.
                for key in ('amount', 'payout'):
                    broker_value = _finite_number(proof.get(key))
                    linked_value = _finite_number(out.get(key))
                    out[key] = broker_value if broker_value == linked_value else None
                side = proof.get('purchased_direction')
                out['purchased_direction'] = (side if side in ('CALL', 'PUT')
                    and side == out.get('purchased_direction') else None)
                out['known_at'] = max(int(linked_at), int(proven[1]))
            return out
        return None

    def _outcome_stats(self, scope_key: str, as_of: int) -> dict:
        """Agregado de TODO o escopo: UMA verdade por operação (última revisão
        conhecida no as_of, nunca todas as revisões como operações separadas),
        só outcomes com proveniência verificada."""
        clause, cparams = self._acct_clause(as_of)
        ops = self.conn.execute(
            "SELECT operation_id FROM decision_snapshots"
            " WHERE scope_key=? AND ingested_ts<=? AND captured_ts<=?"
            " AND ingested_ts>?" + clause,
            (scope_key, as_of, as_of, read_cut_ts(self.conn)) + cparams).fetchall()
        wins = losses = 0
        for op_id in {r[0] for r in ops}:
            out = self._latest_outcome(op_id, as_of)
            if out is None:
                continue
            if out.get("won") is True:
                wins += 1
            elif out.get("won") is False:
                losses += 1
        total = wins + losses
        return {"settled": total, "wins": wins, "losses": losses,
                "win_rate": round(wins / total, 4) if total else None}

    def _consolidations(self, scope_key: str, as_of: int):
        """Consolidações CONHECIDAS no as_of (available_at<=as_of e
        cutoff<=as_of; última versão por período), limitadas: MAX_CONSOL por
        tipo. Contagens descritivas, não habilidade/calibração. Tabela
        ausente = lista vazia."""
        if self.conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table'"
                " AND name='memory_consolidations'").fetchone() is None:
            return [], 0
        out, total, trunc = [], 0, 0
        label = self.partition_label()
        if label is None:
            self._consol_trunc = 0
            return [], 0  # sem partição: nenhuma consolidação elegível
        scope_key = f"{scope_key}|{label}"
        for kind, limit in MAX_CONSOL.items():
            # última versão ELEGÍVEL por período escolhida no SQL, ANTES do
            # limite; total = todos os períodos elegíveis (contagem exata)
            base = (" FROM memory_consolidations m WHERE kind=? AND scope_key=?"
                    " AND available_at<=? AND cutoff_ts<=? AND period_start<=?"
                    " AND available_at>?"
                    " AND version=(SELECT MAX(version) FROM"
                    " memory_consolidations x WHERE x.kind=m.kind"
                    " AND x.scope_key=m.scope_key"
                    " AND x.period_start=m.period_start"
                    " AND x.available_at<=? AND x.cutoff_ts<=?)")
            args = (kind, scope_key, as_of, as_of, as_of, read_cut_ts(self.conn),
                    as_of, as_of)
            total += self.conn.execute(
                "SELECT COUNT(*)" + base, args).fetchone()[0]
            rows = self.conn.execute(
                "SELECT derivation_id, period_start, version, cutoff_ts,"
                " input_hash, payload" + base +
                " ORDER BY period_start DESC LIMIT ?",
                args + (limit,)).fetchall()
            for did, ps, ver, cut, ih, pl in rows:
                st = dict(json.loads(pl).get("stats", {}))
                for k in ("by_regime", "by_agent"):  # bounded por chave
                    d = st.get(k) or {}
                    st[k] = {a: d[a] for a in sorted(d)[:MAX_BREAKDOWN_KEYS]}
                    om = max(0, len(d) - MAX_BREAKDOWN_KEYS)
                    st[k + "_omitted"] = om
                    trunc += om
                out.append({
                    "kind": kind, "period_start": ps, "version": ver,
                    "derivation_id": did, "cutoff_ts": cut, "input_hash": ih,
                    "stats": st,
                    "rule": "oldest_decision_per_operation_last_round",
                    "nature": "descriptive_counts_not_skill_not_calibrated"})
        self._consol_trunc = trunc
        return out, total

    def package(self, *, role: str, scope: dict, decision_id: str,
                as_of: int) -> dict:
        role = str(role)[:60]
        budget = ROLE_BUDGETS.get(_role_key(role), DEFAULT_BUDGET)
        scope_key = normalize_scope_key(scope)
        as_of = int(as_of)

        aclause, aparams = self._acct_clause(as_of)
        filt = ("scope_key=? AND captured_ts<=? AND ingested_ts<=?"
                " AND ingested_ts>?" + aclause)
        fparams = (scope_key, as_of, as_of, read_cut_ts(self.conn)) + aparams
        total_snaps = self.conn.execute(
            f"SELECT COUNT(*) FROM decision_snapshots WHERE {filt}",
            fparams).fetchone()[0]
        rows = self.conn.execute(
            "SELECT decision_id, operation_id, payload, captured_ts"
            f" FROM decision_snapshots WHERE {filt}"
            " ORDER BY captured_ts DESC, decision_id DESC LIMIT ?",
            fparams + (MAX_SNAPSHOTS,)).fetchall()
        recent = []
        for did, op_id, payload, ts in rows:
            snap = json.loads(payload)
            votes = self.conn.execute(
                "SELECT agent_id, vote FROM agent_votes WHERE decision_id=?"
                " ORDER BY agent_id, round_id", (did,)).fetchall()
            approvals = sum(1 for _, v in votes
                            if json.loads(v).get("approve") is True)
            out = self._latest_outcome(op_id, as_of)
            outcome = "indisponível"
            if out is not None:
                outcome = {"won": out.get("won"),
                           "profit": out.get("profit"),
                           "evidence": out.get("evidence")}
            recent.append({
                "decision_id": did, "captured_ts": ts,
                "direction": snap.get("direction"),
                "regime": snap.get("regime"), "payout": snap.get("payout"),
                "outcome": outcome,
                "votes": len(votes), "approvals": approvals,
            })

        consol, consol_total = self._consolidations(scope_key, as_of)
        recent = [r for r in recent if not is_forbidden(r)]
        consol = [c for c in consol if not is_forbidden(c)]
        package = {
            "role": role,
            "scope_key": scope_key,
            "partition": self.partition_label(),
            "as_of": as_of,
            "recent_decisions": recent,
            "consolidations": consol,
            "features": {
                "decisions_in_scope": int(total_snaps),
                "recent_approval_rate": (
                    round(sum(r["approvals"] for r in recent)
                          / sum(r["votes"] for r in recent), 4)
                    if recent and sum(r["votes"] for r in recent) else None),
                "outcomes": self._outcome_stats(scope_key, as_of),
            },
            "omitted": {
                "decisions": max(0, int(total_snaps) - len(recent)),
                "consolidations": max(0, consol_total - len(consol)),
            },
        }

        def _dump() -> str:
            return json.dumps(package, sort_keys=True, ensure_ascii=False,
                              separators=(",", ":"))

        # redução determinística até caber: consolidações (derivadas) ->
        # recentes -> externos -> payloads
        body = _dump()
        while len(body) > budget and package["consolidations"]:
            package["consolidations"].pop()  # mensal, semanal, diário antigo
            package["omitted"]["consolidations"] = (
                consol_total - len(package["consolidations"]))
            body = _dump()
        while len(body) > budget and package["recent_decisions"]:
            package["recent_decisions"].pop()
            package["omitted"]["decisions"] = (
                int(total_snaps) - len(package["recent_decisions"]))
            body = _dump()
        if len(body) > budget:  # orçamento mínimo impossível: pacote vazio honesto
            package["recent_decisions"] = []
            package["consolidations"] = []
            package["omitted"]["consolidations"] = consol_total
            package["omitted"]["decisions"] = int(total_snaps)
            body = _dump()
        package["content_hash"] = _sha(body)
        package["budget_chars"] = budget
        # serialização VÁLIDA e bounded pronta para o prompt (sem corte cru)
        package["prompt_json"] = json.dumps(
            {k: package[k] for k in (
                "recent_decisions", "consolidations",
                "features", "omitted")},
            ensure_ascii=False, separators=(",", ":"))

        receipt = {
            "decision_id": str(decision_id), "role": role,
            "filters": {"scope_key": scope_key, "as_of": as_of,
                        "partition": self.partition_label()},
            "ranking": "captured_ts DESC, decision_id DESC",
            "ids": [r["decision_id"] for r in package["recent_decisions"]],
            "consolidation_ids": [c["derivation_id"]
                                  for c in package["consolidations"]],
            "consolidation_ranking":
                "period_start DESC, latest eligible version per period",
            "consolidation_coverage": {
                "eligible_periods": consol_total,
                "selected": len(package["consolidations"]),
                "limits": MAX_CONSOL,
                "prebudget_breakdown_keys_truncated": getattr(
                    self, "_consol_trunc", 0)},
            "omitted": package["omitted"],
            "coverage": {"decisions_in_scope": int(total_snaps)},
            "budget_chars": budget,
            "content_hash": package["content_hash"],
        }
        self.ledger.record_retrieval_receipt(
            decision_id=str(decision_id), role=role, receipt=receipt)
        return package
