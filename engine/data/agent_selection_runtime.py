# -*- coding: utf-8 -*-
"""Runtime de seleção de análise pelo agente (contract120, frente D).

Módulo NOVO e aditivo. REUSA sem reimplementar (handoff D / integrador B):
- engine/agents/analysis_selection.py: parser JSON estrito + AnalysisSelection;
- engine/data/history_repository.py: fetch_page(), aggregate, caps 512/8.

v3 (revisão dev A, rodada 3): cobertura agregada NÃO é scan-free (índice
  percorre o range): query limitada por progress_handler (ticks de opcodes) e
  deadline, sem alegação 'bounded'; budget tem LATCH (exausto = nenhum IO
  adicional, nem cache); contadores renomeados serialized_bytes (JSON de
  saída, nunca IO físico).
v2 (revisão dev A):
- descoberta de cobertura BOUNDED (agregado SQL com cutoff, 1 linha, sem
  fetchall, sem vazar cobertura futura), debitada no orçamento e cacheada por
  decisão (o recibo NÃO re-varre);
- fallback host_fallback só com flag explícita + policy_version configurada e
  igual + identidade do host (host_id); caso contrário rejeita SEM recibo;
- orçamento com PRÉ-CHECK antes de cada fetch_page e verificação de deadline
  também em torno das queries de cobertura;
- boundary de serve() REVALIDA todos os campos canônicos (isinstance não é
  validação: dataclass pode ser construído direto);
- lacunas de BORDA detectadas: effective_window é a janela realmente servida;
- selection_id inclui digest canônico da proposta + identidade + policy +
  round_id (idempotente por construção).

Escopo: validar a proposta NÃO CONFIÁVEL do agente, servir páginas read-only do
repositório local com orçamento CUMULATIVO por decisão, e emitir o recibo
auditável (engine/data/analysis_receipt.py) via hook de persistência do B (P1).
Não altera risco, stake, duração 120, latch, cooldowns, REAL nem fonte de preços.
Sem rede, sem download, sem escrita fora do hook.
"""

from __future__ import annotations

import hashlib
import threading
import weakref
import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Mapping, Optional, Sequence

from engine.agents.analysis_selection import (
    CANDLE_TYPES,
    DISPLAY_TYPES,
    POLICY_VERSION,
    AnalysisSelection,
    SelectionError,
)
from engine.data.history_repository import (
    BASE_GRANULARITY_S,
    MAX_BARS_PER_PAGE,
    MAX_PAGES_PER_DECISION,
    fetch_page,
    validate_granularity,
)

from engine.data.coverage_catalog import (
    catalog_covers,
    latest_snapshot,
)
from engine.data.analysis_receipt import (
    NullReceiptHook,
    ReceiptError,
    build_receipt,
    content_hash,
)

CODE_VERSION = "agent_selection_runtime_v3"

# Limite técnico DESTE módulo para a query de cobertura: o progress_handler do
# sqlite é chamado a cada ~1000 opcodes; 100 ticks ~= 100 mil opcodes. Valor
# declarado e injetável pelo host (não é número de domínio inventado).
COVERAGE_OPCODE_TICKS_DEFAULT = 100

_ID_HASH_LEN = 16


class SelectionRuntimeError(ValueError):
    """Falha de runtime com reason_code estável [a-z0-9_]."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason


@dataclass(frozen=True)
class HostBudget:
    """Orçamento EXPLÍCITO herdado do host. Sem número inventado: max_pages é o
    teto técnico já existente no repositório (8/decisão); bytes/ms só existem se
    o host declarar. O teto de 300 s do debate é do host: ele injeta o restante
    em max_ms; este módulo mede e corta, nunca define o teto por conta própria."""
    max_pages: int = MAX_PAGES_PER_DECISION
    max_bytes: Optional[int] = None
    max_ms: Optional[int] = None

    def __post_init__(self) -> None:
        if isinstance(self.max_pages, bool) or not isinstance(self.max_pages, int) \
                or not 1 <= self.max_pages <= MAX_PAGES_PER_DECISION:
            raise ValueError(f"max_pages deve estar em 1..{MAX_PAGES_PER_DECISION}")
        for name in ("max_bytes", "max_ms"):
            v = getattr(self, name)
            if v is not None and (isinstance(v, bool) or not isinstance(v, int) or v <= 0):
                raise ValueError(f"{name}: inteiro > 0 quando declarado")

    def to_dict(self) -> dict:
        d = {"pages": self.max_pages}
        if self.max_bytes is not None:
            d["max_bytes"] = self.max_bytes
        if self.max_ms is not None:
            d["max_ms"] = self.max_ms
        return d


@dataclass
class _BudgetTracker:
    """Acumulado por DECISÃO: nunca zera por agente nem por retry. LATCH: uma
    vez exausto, TODA operação posterior falha antes de qualquer IO."""
    budget: HostBudget
    pages_used: int = 0
    bytes_used: int = 0
    started_mono: float = field(default=0.0)
    exhausted: bool = False

    def _ensure_open(self) -> None:
        if self.exhausted:
            raise SelectionRuntimeError(
                "budget_exceeded", "orçamento esgotado (latch): nenhum IO adicional")

    def _exceed(self, detail: str) -> None:
        self.exhausted = True
        raise SelectionRuntimeError("budget_exceeded", detail)

    def _check_ms(self, now_mono: float) -> None:
        if self.budget.max_ms is not None:
            elapsed_ms = int((now_mono - self.started_mono) * 1000)
            if elapsed_ms > self.budget.max_ms:
                self._exceed(f"tempo {elapsed_ms}ms > teto {self.budget.max_ms}ms")

    def _check_bytes(self) -> None:
        if self.budget.max_bytes is not None and self.bytes_used > self.budget.max_bytes:
            self._exceed(f"serialized_bytes {self.bytes_used} > teto {self.budget.max_bytes}")

    def check_page_allowed(self, now_mono: float) -> None:
        """PRÉ-CHECK antes de qualquer leitura de página: latch, teto de
        páginas, bytes já no teto e tempo vencido barram ANTES do fetch."""
        self._ensure_open()
        if self.pages_used + 1 > self.budget.max_pages:
            self._exceed(
                f"página {self.pages_used + 1} excederia teto {self.budget.max_pages} "
                "(cumulativo por decisão)")
        if self.budget.max_bytes is not None and self.bytes_used >= self.budget.max_bytes:
            self._exceed(
                f"serialized_bytes {self.bytes_used} já no teto {self.budget.max_bytes}")
        self._check_ms(now_mono)

    def check_cache_allowed(self, now_mono: float) -> None:
        """Pré-check de latch/tempo/bytes ANTES até de ler o cache de cobertura."""
        self._ensure_open()
        if self.budget.max_bytes is not None and self.bytes_used >= self.budget.max_bytes:
            self._exceed(
                f"serialized_bytes {self.bytes_used} já no teto {self.budget.max_bytes}")
        self._check_ms(now_mono)

    def consume_page(self, page: Mapping, now_mono: float) -> None:
        """PÓS-CHECK: debita a página entregue e revalida bytes/tempo medidos."""
        self._ensure_open()
        self.pages_used += 1
        self.bytes_used += len(json.dumps(page, ensure_ascii=False).encode("utf-8"))
        self._check_bytes()
        self._check_ms(now_mono)

    def consume_query(self, payload: Any, now_mono: float) -> None:
        """Debita uma query auxiliar (cobertura) no MESMO orçamento."""
        self._ensure_open()
        self._check_ms(now_mono)  # deadline também ANTES/durante queries
        self.bytes_used += len(json.dumps(payload, ensure_ascii=False,
                                          default=str).encode("utf-8"))
        self._check_bytes()
        self._check_ms(now_mono)

    def used_dict(self, now_mono: float) -> dict:
        # serialized_bytes: tamanho do JSON entregue ao chamador - NUNCA IO físico
        d = {"pages": self.pages_used, "serialized_bytes": self.bytes_used}
        d["ms"] = int((now_mono - self.started_mono) * 1000)
        return d


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _coverage_query(conn: Any, symbol: str, cutoff_epoch: int, *,
                    max_opcode_ticks: int, monotonic: Any,
                    deadline_mono: Optional[float]) -> dict:
    """Cobertura do símbolo ATÉ o cutoff via agregado MIN/MAX/COUNT.

    HONESTIDADE DE CUSTO: o agregado PERCORRE o range do índice (1 linha de
    saída != leitura bounded). Por isso a query roda sob progress_handler do
    sqlite com limite de ticks de opcodes E deadline de wall-clock; ao estourar,
    a query é abortada (OperationalError) e o chamador registra
    coverage_unavailable - nunca uma cobertura fingida. Sem digest de conteúdo
    (exigiria varrer) e sem enumeração de lacunas (chegam via fetch_page).
    """
    import sqlite3 as _sq

    state = {"ticks": 0}

    def _unavailable(st, reason):
        return {
            "schema": "omnidayt.coverage_summary.v2",
            "symbol": symbol,
            "base_granularity_s": BASE_GRANULARITY_S,
            "cutoff_epoch": cutoff_epoch,
            "status": "coverage_unavailable",
            "abort_reason": reason,
            "opcode_ticks": st["ticks"],
            "bars": None, "start_epoch": None, "end_epoch": None,
            "content_digest": None, "gaps": None,
            "source": "local_sqlite:candles",
        }

    def _handler() -> int:
        state["ticks"] += 1
        if state["ticks"] > max_opcode_ticks:
            return 1
        if deadline_mono is not None and monotonic() > deadline_mono:
            return 1
        return 0

    aborted = False
    if max_opcode_ticks < 1:       # orçamento global de ticks esgotado: sem IO
        return _unavailable(state, "coverage_tick_budget_exhausted")
    conn.set_progress_handler(_handler, 1000)
    try:
        row = conn.execute(
            "SELECT MIN(epoch), MAX(epoch), COUNT(*) FROM candles"
            " WHERE symbol=? AND granularity_s=? AND epoch<?",
            (symbol, BASE_GRANULARITY_S, cutoff_epoch),
        ).fetchone()
    except _sq.OperationalError:
        aborted = True
        row = None
    finally:
        conn.set_progress_handler(None, 0)
    if aborted or row is None:
        return {
            "schema": "omnidayt.coverage_summary.v2",
            "symbol": symbol,
            "base_granularity_s": BASE_GRANULARITY_S,
            "cutoff_epoch": cutoff_epoch,
            "status": "coverage_unavailable",
            "abort_reason": "opcode_tick_or_deadline_limit",
            "opcode_ticks": state["ticks"],
            "bars": None, "start_epoch": None, "end_epoch": None,
            "content_digest": None, "gaps": None,
            "source": "local_sqlite:candles",
        }
    count = int(row[2]) if row[2] is not None else 0
    start = int(row[0]) if count else None
    end = int(row[1]) + BASE_GRANULARITY_S if count else None
    return {
        "schema": "omnidayt.coverage_summary.v2",
        "symbol": symbol,
        "base_granularity_s": BASE_GRANULARITY_S,
        "cutoff_epoch": cutoff_epoch,
        "status": "ok",
        "opcode_ticks": state["ticks"],
        "bars": count,
        "start_epoch": start,
        "end_epoch": end,
        "content_digest": None,        # honesto: digest exigiria scan completo
        "gaps": None,                  # honesto: lacunas chegam via fetch_page
        "source": "local_sqlite:candles",
    }


_ACTIVE_ROUNDS: set = set()
# Orçamento COMPARTILHADO por (round, conta) no processo: close()+recriar não
# zera páginas/bytes/latch/ticks. NUNCA descarta entrada (descartar reabriria o
# orçamento): cheio = round novo é RECUSADO (round_registry_full), fail-closed.
# Zera só no reinício do processo (não durável; sem tombstone persistido).
_ROUND_BUDGETS: "dict" = {}
_ROUND_BUDGETS_MAX = 1024
# Cyclic GC can invoke _release_round synchronously while registration holds
# this lock. Reentrancy is same-thread only; other threads remain serialized.
_ACTIVE_LOCK = threading.RLock()


def _release_round(key) -> None:
    with _ACTIVE_LOCK:
        _ACTIVE_ROUNDS.discard(key)


def _open_ro_coverage_conn(conn: Any):
    """Conexão SOMENTE-LEITURA própria para a query de cobertura, derivada do
    arquivo do host. O progress_handler fica nela: nunca toca o do host
    (set_progress_handler(None) apagaria o do host; o sqlite3 não permite
    ler o handler atual). Sem arquivo (":memory:") = None."""
    import sqlite3 as _sq
    try:
        for _, name, path in conn.execute("PRAGMA database_list").fetchall():
            if name == "main" and path:
                return _sq.connect(f"file:{path}?mode=ro", uri=True)
    except Exception:
        return None
    return None


def _no_conn_coverage(symbol: str, cutoff_epoch: int) -> dict:
    return {
        "schema": "omnidayt.coverage_summary.v2", "symbol": symbol,
        "base_granularity_s": BASE_GRANULARITY_S, "cutoff_epoch": cutoff_epoch,
        "status": "coverage_unavailable",
        "abort_reason": "no_dedicated_coverage_connection",
        "opcode_ticks": 0, "bars": None, "start_epoch": None, "end_epoch": None,
        "content_digest": None, "gaps": None, "source": "local_sqlite:candles",
    }


class AgentSelectionRuntime:
    """Valida propostas de agentes e serve histórico local com recibo auditável.

    Uma instância por decisão/round: o orçamento é cumulativo nela. A proposta do
    agente é CONTEÚDO NÃO CONFIÁVEL: o parser estrito a valida E o boundary de
    serve() revalida todos os campos canônicos (isinstance não é validação).
    """

    def __init__(
        self,
        conn: Any,
        *,
        approved_symbols: Sequence[str],
        budget: Optional[HostBudget] = None,
        code_version: str = CODE_VERSION,
        monotonic: Any = None,
        now_fn: Any = None,
        allow_host_fallback: bool = False,
        fallback_policy_version: Optional[str] = None,
        coverage_max_opcode_ticks: int = COVERAGE_OPCODE_TICKS_DEFAULT,
        round_id: str,
        account_scope: Optional[str] = None,
        coverage_conn: Any = None,
        coverage_conn_exclusive: bool = False,
    ) -> None:
        if not isinstance(round_id, str) or not round_id or len(round_id) > 128:
            raise ValueError("round_id obrigatório (1..128 chars): um runtime por round")
        if account_scope is not None and (
                not isinstance(account_scope, str) or not account_scope):
            raise ValueError("account_scope: string não vazia ou None")
        key = (round_id, account_scope)
        with _ACTIVE_LOCK:
            if key in _ACTIVE_ROUNDS:
                raise SelectionRuntimeError(
                    "round_instance_exists",
                    "já existe runtime ativo para este round/conta (close() antes)")
            _ACTIVE_ROUNDS.add(key)
        self._round_key = key
        self._finalizer = weakref.finalize(self, _release_round, key)
        self._round_id = round_id
        self._account_scope = account_scope
        # Query de cobertura: conexão dedicada. coverage_conn do host só vale
        # com coverage_conn_exclusive=True (host afirma que nada mais usa o
        # progress_handler dela). Senão tenta RO derivada do arquivo; senão
        # cobertura vira coverage_unavailable (nunca usa a conn do host).
        if coverage_conn is not None and not coverage_conn_exclusive:
            raise ValueError("coverage_conn exige coverage_conn_exclusive=True")
        self._cov_conn = coverage_conn
        self._cov_owned = False
        self._cov_probe_done = coverage_conn is not None

        if not approved_symbols:
            raise ValueError("approved_symbols não vazio obrigatório (catálogo local aprovado)")
        self._conn = conn
        self._approved = frozenset(approved_symbols)
        self._budget = HostBudget() if budget is None else budget
        self._code_version = code_version
        self._monotonic = monotonic or time.monotonic
        self._now = now_fn or _utc_now
        self._allow_host_fallback = bool(allow_host_fallback)
        if self._allow_host_fallback and not fallback_policy_version:
            raise ValueError("host_fallback exige fallback_policy_version explícita")
        self._fallback_policy_version = fallback_policy_version
        if isinstance(coverage_max_opcode_ticks, bool)                 or not isinstance(coverage_max_opcode_ticks, int)                 or coverage_max_opcode_ticks < 1:
            raise ValueError("coverage_max_opcode_ticks: inteiro >= 1")
        self._coverage_ticks = coverage_max_opcode_ticks   # TOTAL por round
        self._closed = False
        with _ACTIVE_LOCK:
            shared = _ROUND_BUDGETS.get(key)
            if shared is None:
                shared = {"tracker": _BudgetTracker(
                    budget=self._budget, started_mono=self._monotonic()),
                    "cov_ticks": 0, "budget": self._budget,
                    "cov_cap": coverage_max_opcode_ticks}
                if len(_ROUND_BUDGETS) >= _ROUND_BUDGETS_MAX:
                    _ACTIVE_ROUNDS.discard(key)
                    self._finalizer.detach()
                    raise SelectionRuntimeError(
                        "round_registry_full",
                        "registro de orçamento por round cheio: reiniciar o processo")
                _ROUND_BUDGETS[key] = shared
            elif (shared["budget"] != self._budget
                  or shared["cov_cap"] != coverage_max_opcode_ticks):
                _ACTIVE_ROUNDS.discard(key)   # construtor falhou: solta a posse
                self._finalizer.detach()      # GC do objeto meio-construído não solta chave alheia
                raise SelectionRuntimeError(
                    "round_budget_mismatch",
                    "round já tem orçamento diferente neste processo")
        self._shared = shared
        self._tracker = shared["tracker"]
        self._coverage_ticks_used = shared["cov_ticks"]
        self._rejections: list = []
        self._coverage_cache: dict = {}

    def _ensure_open(self) -> None:
        if self._closed:
            raise SelectionRuntimeError("runtime_closed", "close() já chamado")

    def close(self) -> None:
        """Fecha de forma STICKY (discover/validate/serve recusam antes de
        qualquer IO), libera a posse do round e fecha a conn RO própria. O
        orçamento do round continua no registro compartilhado."""
        self._closed = True
        if self._cov_owned and self._cov_conn is not None:
            try:
                self._cov_conn.close()
            except Exception:
                pass
            self._cov_conn = None
        self._finalizer()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    # -- descoberta (BOUNDED, debitada, cacheada) ---------------------------

    def discover_manifest(self, symbol: str, *, cutoff_epoch: int) -> dict:
        """Resumo de cobertura até o cutoff, sob limite de opcodes/deadline.

        Agregado MIN/MAX/COUNT percorre o índice (NÃO é scan-free); roda sob
        progress_handler. Se abortar, retorna status coverage_unavailable
        (ausência honesta) - nunca cobertura fingida.
        """
        self._ensure_open()
        self._tracker.check_cache_allowed(self._monotonic())  # latch/tempo/bytes
        if not isinstance(symbol, str) or symbol not in self._approved:
            raise SelectionRuntimeError("symbol_not_approved", str(symbol))
        if isinstance(cutoff_epoch, bool) or not isinstance(cutoff_epoch, int) \
                or cutoff_epoch % BASE_GRANULARITY_S != 0:
            raise SelectionRuntimeError("invalid_cutoff", "cutoff deve ser alinhado ao minuto")
        key = (symbol, cutoff_epoch)
        cached = self._coverage_cache.get(key)
        if cached is not None:
            return cached
        self._tracker.consume_query({"pre": "coverage", "symbol": symbol},
                                    self._monotonic())
        deadline = None
        if self._budget.max_ms is not None:
            deadline = self._tracker.started_mono + self._budget.max_ms / 1000.0
        if not self._cov_probe_done:
            self._cov_conn = _open_ro_coverage_conn(self._conn)
            self._cov_owned = self._cov_conn is not None
            self._cov_probe_done = True
        remaining = self._coverage_ticks - self._coverage_ticks_used
        if self._cov_conn is None:
            cov = _no_conn_coverage(symbol, cutoff_epoch)
        else:
            cov = self._coverage_from_catalog(symbol, cutoff_epoch)
            if cov is None:
                cov = _coverage_query(self._cov_conn, symbol, cutoff_epoch,
                                      max_opcode_ticks=remaining,
                                      monotonic=self._monotonic,
                                      deadline_mono=deadline)
        self._coverage_ticks_used += int(cov.get("opcode_ticks") or 0)
        self._shared["cov_ticks"] = self._coverage_ticks_used
        self._tracker.consume_query(cov, self._monotonic())
        digest = hashlib.sha256(
            json.dumps(cov, sort_keys=True, ensure_ascii=False,
                       default=str).encode("utf-8")
        ).hexdigest()
        out = {
            "manifest_id": f"cov:{symbol}:{cutoff_epoch}:{digest[:_ID_HASH_LEN]}",
            "content_hash": digest,
            "manifest": cov,
        }
        self._coverage_cache[key] = out
        return out

    def _coverage_from_catalog(self, symbol: str, cutoff_epoch: int) -> Optional[dict]:
        """Snapshot as-of (por candle epoch) mais recente com as_of_epoch <=
        cutoff, lido por PK na conexão de cobertura dedicada (1 linha). Sem
        tabela, sem as_of compatível ou cobertura insuficiente => None
        (fallback para a query limitada). as_of vazio NÃO prova ausência."""
        import sqlite3 as _sq

        try:
            row = latest_snapshot(self._cov_conn, symbol, cutoff_epoch)
        except _sq.OperationalError:
            return None
        if row is None or not catalog_covers(row, cutoff_epoch):
            return None
        return {
            "schema": "omnidayt.coverage_summary.v2",
            "symbol": symbol,
            "base_granularity_s": BASE_GRANULARITY_S,
            "cutoff_epoch": cutoff_epoch,
            "status": "ok",
            "opcode_ticks": 0,           # leitura por PK, sem varredura
            "bars": row["bar_count"],
            "start_epoch": row["first_epoch"],
            "end_epoch": int(row["last_epoch"]) + BASE_GRANULARITY_S,
            "gap_count": row["gap_count"],
            "catalog_version": row["catalog_version"],
            "as_of_epoch": row["as_of_epoch"],
            "content_digest": None,      # honesto: digest exigiria scan
            "gaps": None,                # honesto: posições vêm via fetch_page
            "source": "coverage_catalog",
        }

    # -- proposta (não confiável) ------------------------------------------

    def validate_proposal(
        self,
        proposal_json: str,
        *,
        proposed_by: str,
        justification: Optional[str] = None,
    ) -> AnalysisSelection:
        """Valida o JSON estrito do agente via parser EXISTENTE (sem reimplementar).

        Rejeições são registradas com digest + reason_code para o recibo.
        """
        self._ensure_open()
        digest = content_hash(proposal_json) if isinstance(proposal_json, str) else "0" * 64
        try:
            selection = AnalysisSelection.from_json(proposal_json, approved_symbols=self._approved)
        except SelectionError as exc:
            self._rejections.append({
                "proposed_by": proposed_by,
                "digest": digest,
                "reason_code": exc.reason,
            })
            raise SelectionRuntimeError(exc.reason) from exc
        except Exception:
            self._rejections.append({
                "proposed_by": proposed_by,
                "digest": digest,
                "reason_code": "invalid_envelope",
            })
            raise
        return selection

    # -- serviço paginado com orçamento cumulativo --------------------------

    def serve(
        self,
        selection: AnalysisSelection,
        *,
        proposed_by: str,
        round_id: str,
        cutoff_epoch: int,
        justification: Optional[str] = None,
        fallback: Optional[Mapping] = None,
        account_scope: Optional[str] = None,
        receipt_hook: Any = None,
    ):
        """Serve a janela pedida em páginas bounded, com recibo ao final.

        Retorna (paginas, receipt, persist_ref). Janela além do cutoff é servida
        só até o cutoff e marcada partial (nunca vela em formação); início já não
        fechado é recusado. effective_window no recibo é a janela REALMENTE
        servida; lacunas de borda e internas viram missing_ranges + partial.
        Falha de budget levanta SelectionRuntimeError('budget_exceeded').
        """
        self._ensure_open()
        if round_id != self._round_id:
            raise SelectionRuntimeError(
                "round_mismatch", "serve() fora do round deste runtime")
        if account_scope is None:
            account_scope = self._account_scope
        elif account_scope != self._account_scope:
            raise SelectionRuntimeError(
                "account_scope_mismatch", "escopo de conta difere do runtime")
        self._revalidate_boundary(selection, proposed_by)
        self._check_fallback(fallback, proposed_by)
        g = selection.granularity_s
        start, end = selection.history_start_epoch, selection.history_end_epoch
        if cutoff_epoch % BASE_GRANULARITY_S != 0:
            raise SelectionRuntimeError("invalid_cutoff", "cutoff deve ser alinhado ao minuto")
        if start >= cutoff_epoch:
            self._record_rejection(proposed_by, selection, "window_not_closed")
            raise SelectionRuntimeError(
                "window_not_closed", "início da janela não está fechado no cutoff")

        effective_end = min(end, cutoff_epoch)
        end_clamped_missing = []
        if effective_end < end:
            end_clamped_missing.append((effective_end, end))

        heikin = selection.candle_type == "heikin_ashi"
        pages = []
        cursor: Optional[int] = None
        while True:
            self._tracker.check_page_allowed(self._monotonic())  # PRÉ-CHECK
            page = fetch_page(
                self._conn, selection.symbol, g, start, effective_end,
                cutoff_epoch=cutoff_epoch, cursor=cursor,
                limit=MAX_BARS_PER_PAGE, heikin=heikin,
            )
            self._tracker.consume_page(page, self._monotonic())  # PÓS-CHECK
            pages.append(page)
            cursor = page.get("next_cursor")
            if cursor is None or page["bar_count"] == 0:
                break
        all_bars = [b for p in pages for b in p["bars"]]
        if not all_bars:
            raise SelectionRuntimeError("missing_input", "nenhuma barra fechada na janela")

        # Janela REALMENTE servida + lacunas de BORDA (não só gaps internos)
        first_ep = min(int(b["epoch"]) for b in all_bars)
        last_end = max(int(b["epoch"]) for b in all_bars) + g
        if first_ep > start:
            end_clamped_missing.append((start, first_ep))
        if last_end < effective_end:
            end_clamped_missing.append((last_end, effective_end))
        served = (first_ep, last_end)

        receipt = self._build_receipt(
            selection, pages=pages, proposed_by=proposed_by, round_id=round_id,
            cutoff_epoch=cutoff_epoch, requested=(start, end), served=served,
            extra_missing=end_clamped_missing,
            justification=justification, fallback=fallback,
            account_scope=account_scope,
        )
        hook = receipt_hook if receipt_hook is not None else NullReceiptHook()
        persist_ref = hook.persist_selection_receipt(receipt.to_dict())
        return pages, receipt, persist_ref

    # -- internos -----------------------------------------------------------

    def _revalidate_boundary(self, selection: Any, proposed_by: str) -> None:
        """Revalida a proposta canônica no boundary: isinstance NÃO é validação
        (a dataclass é construível direto, contornando o parser)."""
        def reject(reason: str) -> None:
            digest = "0" * 64
            if isinstance(selection, AnalysisSelection):
                try:
                    digest = content_hash(selection.canonical())
                except Exception:
                    pass
            self._rejections.append({
                "proposed_by": proposed_by, "digest": digest, "reason_code": reason,
            })
            raise SelectionRuntimeError(reason)

        if not isinstance(selection, AnalysisSelection):
            reject("invalid_envelope")
        if not isinstance(selection.symbol, str) or selection.symbol not in self._approved:
            reject("symbol_not_approved")
        try:
            validate_granularity(selection.granularity_s)
        except ValueError:
            reject("granularity_unsupported")
        if selection.candle_type not in CANDLE_TYPES:
            reject("candle_type_unsupported")
        if selection.display_type not in DISPLAY_TYPES:
            reject("display_type_unsupported")
        start, end = selection.history_start_epoch, selection.history_end_epoch
        g = selection.granularity_s
        if isinstance(start, bool) or isinstance(end, bool) \
                or not isinstance(start, int) or not isinstance(end, int) \
                or start < 0 or not start < end:
            reject("invalid_history_window")
        if start % g != 0 or end % g != 0:
            reject("invalid_history_window")
        refs = selection.evidence_refs
        if (not isinstance(refs, (tuple, list))
                or any(not isinstance(r, str) or not r or len(r) > 256 for r in refs)
                or len(refs) > 32):
            reject("invalid_evidence_refs")

    def _check_fallback(self, fallback: Optional[Mapping], proposed_by: str) -> None:
        """host_fallback só com flag explícita + policy configurada e igual +
        identidade do host. Qualquer violação rejeita SEM recibo."""
        if fallback is None:
            return
        reason: Optional[str] = None
        if not isinstance(fallback, Mapping) or fallback.get("kind") != "host_fallback":
            reason = "invalid_fallback"
        elif not self._allow_host_fallback:
            reason = "fallback_not_allowed"
        elif not isinstance(fallback.get("policy_version"), str) \
                or fallback.get("policy_version") != self._fallback_policy_version:
            reason = "fallback_policy_mismatch"
        elif not isinstance(fallback.get("host_id"), str) or not fallback.get("host_id") \
                or len(fallback.get("host_id")) > 128:
            reason = "fallback_host_identity_missing"
        elif not isinstance(fallback.get("reason_code"), str) or not fallback.get("reason_code"):
            reason = "invalid_fallback"
        if reason is not None:
            self._rejections.append({
                "proposed_by": proposed_by,
                "digest": content_hash(dict(fallback) if isinstance(fallback, Mapping) else str(fallback)),
                "reason_code": reason,
            })
            raise SelectionRuntimeError(reason)

    def _record_rejection(self, proposed_by: str, selection: AnalysisSelection, reason: str) -> None:
        self._rejections.append({
            "proposed_by": proposed_by,
            "digest": content_hash(selection.canonical()),
            "reason_code": reason,
        })

    def _selection_id(self, selection: AnalysisSelection, proposed_by: str,
                      round_id: str) -> str:
        """ID = round + digest canônico da proposta + identidade + policy + versão.

        Idempotente por construção: mesma rodada + mesma proposta + mesmo
        proposer => mesmo ID; qualquer diferença (inclusive display_type, que
        entra no canonical) => ID distinto. Nunca depende só do conteúdo lido.
        """
        material = "|".join((
            selection.canonical(), proposed_by, POLICY_VERSION,
            self._code_version, round_id,
        ))
        digest = hashlib.sha256(material.encode("utf-8")).hexdigest()
        return f"sel:{round_id}:{digest[:_ID_HASH_LEN]}"

    def _build_receipt(
        self,
        selection: AnalysisSelection,
        *,
        pages: list,
        proposed_by: str,
        round_id: str,
        cutoff_epoch: int,
        requested: tuple,
        served: tuple,
        extra_missing: list,
        justification: Optional[str],
        fallback: Optional[Mapping],
        account_scope: Optional[str],
    ):
        page_refs = []
        missing = list(extra_missing)
        partial = bool(missing)
        for i, page in enumerate(pages):
            phash = content_hash(page)
            bars = page["bars"]
            page_refs.append({
                "page_id": f"page:{selection.symbol}:{i}:{phash[:_ID_HASH_LEN]}",
                "start_epoch": bars[0]["epoch"] if bars else served[0],
                "end_epoch": (bars[-1]["epoch"] + selection.granularity_s) if bars else served[0],
                "bar_count": page["bar_count"],
                "content_hash": phash,
            })
            for m in page.get("missing", []):
                if "end" in m:
                    rng = (int(m["start"]), int(m["end"]))
                else:
                    bucket = int(m.get("bucket_start", 0))
                    rng = (bucket, bucket + selection.granularity_s)
                missing.append(rng)
            if page.get("partial_history"):
                partial = True
        # Cobertura CACHEADA por decisão: o recibo NÃO re-executa a query.
        mref = self.discover_manifest(selection.symbol, cutoff_epoch=cutoff_epoch)
        manifest_refs = ()
        coverage_status = mref["manifest"].get("status")
        if coverage_status == "ok":
            manifest_refs = ({"manifest_id": mref["manifest_id"],
                              "content_hash": mref["content_hash"]},)
        transform = None
        if selection.candle_type == "heikin_ashi":
            transform = {
                "name": "heikin_ashi",
                "algorithm_version": "heikin_ashi_v1",
                "seed_description": "page_local:primeiro bar da página",
                "page_local_only": True,
            }
        now_mono = self._monotonic()
        used = self._tracker.used_dict(now_mono)
        final_hash = content_hash([p["content_hash"] for p in page_refs])
        receipt = build_receipt(
            selection_id=self._selection_id(selection, proposed_by, round_id),
            policy_version=POLICY_VERSION,
            code_version=self._code_version,
            proposed_by=proposed_by,
            round_id=round_id,
            symbol=selection.symbol,
            analysis_timeframe_s=selection.granularity_s,
            candle_type=selection.candle_type,
            display_type=selection.display_type,
            requested_window=requested,
            effective_window=served,
            cutoff_epoch=cutoff_epoch,
            known_at=self._now(),
            available_at=self._now(),
            manifest_refs=manifest_refs,
            page_refs=tuple(page_refs),
            bar_count=sum(p["bar_count"] for p in pages),
            missing_ranges=tuple(missing),
            partial=partial,
            pages_used=used["pages"],
            budget_initial=self._budget.to_dict(),
            budget_used=used,
            rejected_proposals=tuple(self._rejections),
            final_content=final_hash,
            justification=justification,
            transform=transform,
            serialized_bytes=used["serialized_bytes"],
            elapsed_ms=used["ms"],
            fallback=fallback,
            account_scope=account_scope,
            coverage_status=coverage_status,
            coverage_abort_reason=mref["manifest"].get("abort_reason"),
        )
        return receipt

    @property
    def rejections(self) -> tuple:
        return tuple(self._rejections)
