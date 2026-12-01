# -*- coding: utf-8 -*-
"""Recibo auditável da seleção de análise do agente (contract120, frente D).

Módulo NOVO e aditivo. A PERSISTÊNCIA transacional é P1 do integrador B: este
módulo entrega apenas o objeto serializável + protocolo de hook. Não cria base,
não altera tabelas memory_*, não grava nada por conta própria.

Regras duras (handoff contract120-selection-handoff-D):
- contract_duration_s=120 é SEMPRE separado de analysis_timeframe_s e
  forecast_horizon_s; janela lenta/dados antigos não são previsão de 120 s.
- Custos medidos ou "unknown" honesto; campos opcionais ausentes ficam ausentes
  (nunca preenchidos com defaults inventados).
- Dados grandes por referência local (hash), nunca candle inteiro repetido.
- Sem credenciais nem campos de segredo em nenhum nível.
- display_type é descrição da representação de dados, NÃO prova de gráfico visual
  entregue (UI futura exige inspeção de pixels).
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Mapping, Optional, Protocol

RECEIPT_SCHEMA_VERSION = 1
EXECUTION_PROFILE = "deriv_demo_rise_fall_120_v1"
CONTRACT_DURATION_S = 120
ENVIRONMENT_DEMO = "demo"

_MAX_STR = 512
_MAX_LIST = 64

_SECRET_WORDS = frozenset({
    "secret", "token", "password", "passwd", "credential", "credentials",
    "authorization", "auth", "cookie", "apikey", "passphrase",
})
_SECRET_SUBSTR_RE = re.compile(r"(?i)(api[_-]?key|private[_-]?key|access[_-]?key|client[_-]?secret)")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{1,127}$")


class ReceiptError(ValueError):
    """Recibo inválido (campo obrigatório ausente, formato ou conteúdo proibido)."""


def _is_secret_field(name: str) -> bool:
    lowered = name.lower()
    if _SECRET_SUBSTR_RE.search(lowered):
        return True
    words = {w for w in re.split(r"[^a-z0-9]+", lowered) if w}
    return bool(words & _SECRET_WORDS)


def _check_no_secret_fields(obj: Any, path: str = "") -> None:
    if isinstance(obj, Mapping):
        for key, val in obj.items():
            key_str = str(key)
            if _is_secret_field(key_str):
                raise ReceiptError(f"campo proibido (possível segredo): {path}{key_str}")
            _check_no_secret_fields(val, f"{path}{key_str}.")
    elif isinstance(obj, (list, tuple)):
        for i, val in enumerate(obj):
            _check_no_secret_fields(val, f"{path}[{i}].")


def canonical_json(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def content_hash(obj: Any) -> str:
    return hashlib.sha256(canonical_json(obj)).hexdigest()


def _iso(dt: datetime) -> str:
    if not isinstance(dt, datetime) or dt.tzinfo is None:
        raise ReceiptError("timestamp com timezone obrigatório")
    return dt.astimezone(timezone.utc).isoformat()


def _req_str(value: Any, field_name: str, max_len: int = _MAX_STR) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > max_len:
        raise ReceiptError(f"{field_name}: string 1..{max_len} obrigatória")
    return value


def _req_id(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not _ID_RE.match(value):
        raise ReceiptError(f"{field_name}: identificador inválido {value!r}")
    return value


def _opt_hash(value: Any, field_name: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str) or not _SHA256_RE.match(value):
        raise ReceiptError(f"{field_name}: sha256 hex obrigatório quando presente")
    return value


def _req_epoch(value: Any, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ReceiptError(f"{field_name}: epoch inteiro >= 0 obrigatório")
    return value


@dataclass(frozen=True)
class SelectionReceipt:
    """Recibo da escolha de análise. Campos opcionais ausentes = None (honestos)."""

    # Identidade e versões
    selection_id: str
    schema_version: int
    policy_version: str
    code_version: str
    proposed_by: str            # agente/modelo + versão de prompt, ex.: 'analyst_a@prompt-v3'
    round_id: str

    # Escopo e separação temporal dura
    execution_profile: str      # deriv_demo_rise_fall_120_v1
    environment: str            # 'demo'
    contract_duration_s: int    # 120, fixo neste perfil
    analysis_timeframe_s: int   # granularidade escolhida
    forecast_horizon_s: Optional[int]  # None quando nenhum forecast foi feito

    # Janelas e cutoff
    requested_window: tuple     # (start_epoch, end_epoch)
    effective_window: tuple     # idem, efetivamente servido
    cutoff_epoch: int
    known_at: str               # ISO local do commit do recibo

    # Seleção validada
    symbol: str
    candle_type: str            # standard_ohlc | heikin_ashi
    display_type: str           # candlestick | ohlc_bar | close_line
    justification: Optional[str]  # curta, baseada em evidência; nunca cadeia privada

    # Rastreabilidade por referência (hash), nunca conteúdo grande inline
    manifest_refs: tuple        # ({manifest_id, content_hash}, ...)
    page_refs: tuple            # ({page_id, start_epoch, end_epoch, bar_count, content_hash}, ...)
    bar_count: int
    missing_ranges: tuple       # ((start,end), ...) ausentes reais
    partial: bool

    # Transformação
    transform: Optional[Mapping]  # {name, algorithm_version, seed_description, page_local_only}

    # Custos: medidos ou None (unknown honesto)
    pages_used: int
    serialized_bytes: Optional[int]  # JSON de saída; NUNCA IO físico
    elapsed_ms: Optional[int]
    budget_initial: Mapping     # {pages, max_bytes?, max_ms?} herdado do host
    budget_used: Mapping

    # Recusas/fallback
    rejected_proposals: tuple   # ({proposed_by, digest, reason_code}, ...)
    fallback: Optional[Mapping] # {kind:'host_fallback', policy_version, reason_code}

    # Fechamento
    content_hash: str           # hash do conteúdo final servido (por referência)
    available_at: str           # ISO: quando o conteúdo ficou disponível

    # Partição (opcional, declarada pelo host; ausente = None honesto)
    account_scope: Optional[str] = None  # ex.: 'demo:<account_ref>' do P1
    # Cobertura: 'ok' | 'coverage_unavailable' | None (não consultada). Com
    # coverage_unavailable, manifest_refs fica vazio: ausência explícita.
    coverage_status: Optional[str] = None
    coverage_abort_reason: Optional[str] = None

    def to_dict(self) -> dict:
        d: dict = {
            "schema_version": self.schema_version,
            "selection_id": self.selection_id,
            "policy_version": self.policy_version,
            "code_version": self.code_version,
            "proposed_by": self.proposed_by,
            "round_id": self.round_id,
            "execution_profile": self.execution_profile,
            "environment": self.environment,
            "contract_duration_s": self.contract_duration_s,
            "analysis_timeframe_s": self.analysis_timeframe_s,
            "symbol": self.symbol,
            "candle_type": self.candle_type,
            "display_type": self.display_type,
            "requested_window": list(self.requested_window),
            "effective_window": list(self.effective_window),
            "cutoff_epoch": self.cutoff_epoch,
            "known_at": self.known_at,
            "manifest_refs": [dict(m) for m in self.manifest_refs],
            "page_refs": [dict(p) for p in self.page_refs],
            "bar_count": self.bar_count,
            "missing_ranges": [list(r) for r in self.missing_ranges],
            "partial": self.partial,
            "pages_used": self.pages_used,
            "budget_initial": dict(self.budget_initial),
            "budget_used": dict(self.budget_used),
            "rejected_proposals": [dict(r) for r in self.rejected_proposals],
            "content_hash": self.content_hash,
            "available_at": self.available_at,
        }
        # Opcionais ausentes ficam AUSENTES (honestidade de ausência)
        if self.forecast_horizon_s is not None:
            d["forecast_horizon_s"] = self.forecast_horizon_s
        if self.justification is not None:
            d["justification"] = self.justification
        if self.transform is not None:
            d["transform"] = dict(self.transform)
        if self.serialized_bytes is not None:
            d["serialized_bytes"] = self.serialized_bytes
        if self.elapsed_ms is not None:
            d["elapsed_ms"] = self.elapsed_ms
        if self.fallback is not None:
            d["fallback"] = dict(self.fallback)
        if self.account_scope is not None:
            d["account_scope"] = self.account_scope
        if self.coverage_status is not None:
            d["coverage_status"] = self.coverage_status
        if self.coverage_abort_reason is not None:
            d["coverage_abort_reason"] = self.coverage_abort_reason
        return d

    def digest(self) -> str:
        return content_hash(self.to_dict())


def build_receipt(
    *,
    selection_id: str,
    policy_version: str,
    code_version: str,
    proposed_by: str,
    round_id: str,
    symbol: str,
    analysis_timeframe_s: int,
    candle_type: str,
    display_type: str,
    requested_window: tuple,
    effective_window: tuple,
    cutoff_epoch: int,
    known_at: datetime,
    available_at: datetime,
    manifest_refs: Any = (),
    page_refs: Any = (),
    bar_count: int = 0,
    missing_ranges: tuple = (),
    partial: bool = False,
    pages_used: int = 0,
    budget_initial: Mapping,
    budget_used: Mapping,
    rejected_proposals: tuple = (),
    final_content: Any = None,
    forecast_horizon_s: Optional[int] = None,
    justification: Optional[str] = None,
    transform: Optional[Mapping] = None,
    serialized_bytes: Optional[int] = None,  # JSON de saída; NUNCA IO físico
    elapsed_ms: Optional[int] = None,
    fallback: Optional[Mapping] = None,
    account_scope: Optional[str] = None,
    coverage_status: Optional[str] = None,
    coverage_abort_reason: Optional[str] = None,
) -> SelectionReceipt:
    """Constrói e valida o recibo. Levanta ReceiptError em qualquer violação."""
    if analysis_timeframe_s == CONTRACT_DURATION_S and forecast_horizon_s is None:
        # permitido: análise 120s sem forecast - mas NUNCA afirmar que é previsão 120s
        pass
    receipt = SelectionReceipt(
        selection_id=_req_id(selection_id, "selection_id"),
        schema_version=RECEIPT_SCHEMA_VERSION,
        policy_version=_req_str(policy_version, "policy_version", 128),
        code_version=_req_str(code_version, "code_version", 128),
        proposed_by=_req_str(proposed_by, "proposed_by", 256),
        round_id=_req_id(round_id, "round_id"),
        execution_profile=EXECUTION_PROFILE,
        environment=ENVIRONMENT_DEMO,
        contract_duration_s=CONTRACT_DURATION_S,
        analysis_timeframe_s=_positive_int(analysis_timeframe_s, "analysis_timeframe_s"),
        forecast_horizon_s=(
            _positive_int(forecast_horizon_s, "forecast_horizon_s")
            if forecast_horizon_s is not None else None
        ),
        requested_window=_window(requested_window, "requested_window"),
        effective_window=_window(effective_window, "effective_window"),
        cutoff_epoch=_req_epoch(cutoff_epoch, "cutoff_epoch"),
        known_at=_iso(known_at),
        available_at=_iso(available_at),
        symbol=_req_str(symbol, "symbol", 64),
        candle_type=_one_of(candle_type, ("standard_ohlc", "heikin_ashi"), "candle_type"),
        display_type=_one_of(display_type, ("candlestick", "ohlc_bar", "close_line"), "display_type"),
        justification=_bounded_opt(justification, "justification", 1000),
        manifest_refs=_refs(manifest_refs, "manifest_refs", required_keys=("manifest_id", "content_hash")),
        page_refs=_refs(
            page_refs, "page_refs",
            required_keys=("page_id", "start_epoch", "end_epoch", "bar_count", "content_hash"),
        ),
        bar_count=_nonneg_int(bar_count, "bar_count"),
        missing_ranges=_ranges(missing_ranges),
        partial=bool(partial),
        transform=_transform(transform),
        pages_used=_nonneg_int(pages_used, "pages_used"),
        serialized_bytes=_nonneg_opt(serialized_bytes, "serialized_bytes"),
        elapsed_ms=_nonneg_opt(elapsed_ms, "elapsed_ms"),
        budget_initial=_budget(budget_initial, "budget_initial"),
        budget_used=_budget(budget_used, "budget_used"),
        rejected_proposals=_rejections(rejected_proposals),
        fallback=_fallback(fallback),
        account_scope=_bounded_opt(account_scope, "account_scope", 256),
        coverage_status=(None if coverage_status is None else _one_of(
            coverage_status, ("ok", "coverage_unavailable"), "coverage_status")),
        coverage_abort_reason=_bounded_opt(
            coverage_abort_reason, "coverage_abort_reason", 64),
        content_hash=_opt_hash(
            final_content if isinstance(final_content, str) and _SHA256_RE.match(final_content or "")
            else content_hash(final_content),
            "content_hash",
        ),
    )
    d = receipt.to_dict()
    _check_no_secret_fields(d)
    if len(d) > 64:
        raise ReceiptError("recibo excede 64 campos de topo")
    return receipt


def _positive_int(value: Any, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ReceiptError(f"{field_name}: inteiro > 0 obrigatório")
    return value


def _nonneg_int(value: Any, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ReceiptError(f"{field_name}: inteiro >= 0 obrigatório")
    return value


def _nonneg_opt(value: Any, field_name: str) -> Optional[int]:
    if value is None:
        return None
    return _nonneg_int(value, field_name)


def _one_of(value: Any, allowed: tuple, field_name: str) -> str:
    if value not in allowed:
        raise ReceiptError(f"{field_name}: deve ser um de {list(allowed)}, recebeu {value!r}")
    return value


def _bounded_opt(value: Any, field_name: str, max_len: int) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip() or len(value) > max_len:
        raise ReceiptError(f"{field_name}: string 1..{max_len} quando presente")
    return value


def _window(value: Any, field_name: str) -> tuple:
    if (not isinstance(value, (list, tuple)) or len(value) != 2
            or any(isinstance(v, bool) or not isinstance(v, int) for v in value)):
        raise ReceiptError(f"{field_name}: par (start_epoch, end_epoch) inteiro obrigatório")
    start, end = int(value[0]), int(value[1])
    if start < 0 or end <= start:
        raise ReceiptError(f"{field_name}: janela inválida [{start}, {end})")
    return (start, end)


def _ranges(value: Any) -> tuple:
    out = []
    for i, r in enumerate(value or ()):
        out.append(_window(r, f"missing_ranges[{i}]"))
    return tuple(out)


def _refs(value: Any, field_name: str, *, required_keys: tuple) -> tuple:
    out = []
    for i, item in enumerate(value or ()):
        if not isinstance(item, Mapping):
            raise ReceiptError(f"{field_name}[{i}]: objeto obrigatório")
        for key in required_keys:
            if key not in item:
                raise ReceiptError(f"{field_name}[{i}].{key}: obrigatório")
        if "content_hash" in required_keys:
            _opt_hash(item["content_hash"], f"{field_name}[{i}].content_hash")
        if len(json.dumps(item, ensure_ascii=False)) > 1024:
            raise ReceiptError(f"{field_name}[{i}]: referência grande demais (dados por hash, não inline)")
        out.append(dict(item))
    if len(out) > _MAX_LIST:
        raise ReceiptError(f"{field_name}: máximo {_MAX_LIST} referências")
    return tuple(out)


def _transform(value: Any) -> Optional[Mapping]:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise ReceiptError("transform: objeto obrigatório")
    for key in ("name", "algorithm_version", "seed_description", "page_local_only"):
        if key not in value:
            raise ReceiptError(f"transform.{key}: obrigatório")
    if value["name"] != "heikin_ashi":
        raise ReceiptError("transform.name: única transformação suportada é 'heikin_ashi'")
    if not isinstance(value["page_local_only"], bool):
        raise ReceiptError("transform.page_local_only: bool obrigatório")
    return dict(value)


def _budget(value: Any, field_name: str) -> Mapping:
    if not isinstance(value, Mapping) or not value:
        raise ReceiptError(f"{field_name}: objeto não vazio obrigatório (orçamento explícito do host)")
    for k, v in value.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
            raise ReceiptError(f"{field_name}.{k}: número >= 0 obrigatório")
    if "pages" not in value:
        raise ReceiptError(f"{field_name}.pages: obrigatório")
    return dict(value)


def _rejections(value: Any) -> tuple:
    out = []
    for i, item in enumerate(value or ()):
        if not isinstance(item, Mapping):
            raise ReceiptError(f"rejected_proposals[{i}]: objeto obrigatório")
        for key in ("proposed_by", "digest", "reason_code"):
            if key not in item:
                raise ReceiptError(f"rejected_proposals[{i}].{key}: obrigatório")
        _opt_hash(item["digest"], f"rejected_proposals[{i}].digest")
        out.append(dict(item))
    if len(out) > _MAX_LIST:
        raise ReceiptError(f"rejected_proposals: máximo {_MAX_LIST}")
    return tuple(out)


def _fallback(value: Any) -> Optional[Mapping]:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise ReceiptError("fallback: objeto obrigatório")
    if value.get("kind") != "host_fallback":
        raise ReceiptError("fallback.kind: único tipo admitido é 'host_fallback' rotulado")
    for key in ("policy_version", "reason_code", "host_id"):
        if key not in value:
            raise ReceiptError(f"fallback.{key}: obrigatório")
    host_id = value["host_id"]
    if not isinstance(host_id, str) or not host_id or len(host_id) > 128:
        raise ReceiptError("fallback.host_id: identidade do host obrigatória (1..128 chars)")
    return dict(value)


class ReceiptPersistenceHook(Protocol):
    """Hook que o integrador B implementa para persistir transacionalmente no P1.

    Mapeamento esperado no ecossistema (handoff do B): MemoryLedger.capture_decision
    e afins (record_verified_outcome / link_operation_outcome / bind_operation_account)
    com snapshot/votos/analysis_round_id/decision_id. A frente D NÃO persiste:
    entrega o dict do recibo e recebe uma referência durável (ou exceção). Nunca
    bloquear a análise por falha de persistência sem registrar a falha no caminho
    honesto do chamador.
    """

    def persist_selection_receipt(self, receipt: Mapping) -> str:
        """Persiste o recibo e retorna referência durável (P1). Levanta em falha."""
        ...


class NullReceiptHook:
    """Hook padrão: não persiste nada e deixa isso EXPLÍCITO (retorna ref 'unpersisted')."""

    def persist_selection_receipt(self, receipt: Mapping) -> str:
        _check_no_secret_fields(receipt)
        return "unpersisted:null-hook"
