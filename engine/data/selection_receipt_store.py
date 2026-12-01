"""Hook P1 TRANSACIONAL para o recibo de seleção (preparatório, offline).

Grava o recibo numa tabela insert-only do MESMO sqlite do MemoryLedger, dentro
da transação atômica dele (ledger._atomic). Chave = selection_id; replay com o
mesmo digest devolve a mesma ref; digest diferente = conflito (nada muda).
Escopo: o hook é criado para UM round e UMA conta; recibo de outro round ou
com account_scope diferente de 'demo:<pseudônimo>' é recusado antes de gravar.
Falha de gravação levanta (o chamador decide; nada de ref falsa).
Não liga ao orchestrator, não prova E2E, não libera ordem."""
from __future__ import annotations

import json
import sqlite3
from typing import Mapping

from engine.data.analysis_receipt import _check_no_secret_fields, content_hash

_DDL = """CREATE TABLE IF NOT EXISTS selection_receipts(
  selection_id TEXT PRIMARY KEY,
  round_id TEXT NOT NULL,
  account_scope TEXT NOT NULL,
  digest TEXT NOT NULL,
  payload TEXT NOT NULL,
  ingested_ts INTEGER NOT NULL)"""


class ReceiptStoreError(ValueError):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class LedgerReceiptHook:
    def __init__(self, ledger, *, round_id: str, account_ref):
        if not round_id or account_ref in (None, ""):
            raise ValueError("round_id e account_ref obrigatórios")
        self._ledger = ledger
        self._round_id = round_id
        self.account_scope = "demo:" + ledger.account_pseudonym(account_ref)
        # Nunca commita transação alheia: DDL só fora de transação (o sqlite3
        # do Python não abre transação implícita para CREATE TABLE).
        if ledger.conn.in_transaction:
            raise ReceiptStoreError("transaction_pending")
        ledger.conn.execute(_DDL)

    def persist_selection_receipt(self, receipt: Mapping) -> str:
        _check_no_secret_fields(receipt)
        if receipt.get("round_id") != self._round_id:
            raise ReceiptStoreError("round_mismatch")
        if receipt.get("account_scope") != self.account_scope:
            raise ReceiptStoreError("account_scope_mismatch")
        sid = receipt.get("selection_id")
        if not isinstance(sid, str) or not sid:
            raise ReceiptStoreError("selection_id_required")
        digest = content_hash(dict(receipt))
        payload = json.dumps(receipt, sort_keys=True, ensure_ascii=False,
                             default=str)
        ref = f"p1:selection_receipt:{sid}:{digest[:16]}"
        if self._ledger.conn.in_transaction:   # _atomic() commitaria o caller
            raise ReceiptStoreError("transaction_pending")
        try:
            with self._ledger._atomic():
                row = self._ledger.conn.execute(
                    "SELECT digest FROM selection_receipts WHERE selection_id=?",
                    (sid,)).fetchone()
                if row is not None:
                    if row[0] != digest:
                        raise ReceiptStoreError("selection_id_conflict")
                    return ref
                self._ledger.conn.execute(
                    "INSERT INTO selection_receipts(selection_id, round_id,"
                    " account_scope, digest, payload, ingested_ts)"
                    " VALUES(?,?,?,?,?,?)",
                    (sid, self._round_id, self.account_scope, digest, payload,
                     int(self._ledger.clock())))
        except sqlite3.OperationalError:
            raise ReceiptStoreError("store_unavailable")
        return ref
