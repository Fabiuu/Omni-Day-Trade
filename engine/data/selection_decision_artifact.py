# -*- coding: utf-8 -*-
"""Artefato de decisão/comparação entre seleções (frente D, v4).

PROVENIÊNCIA AUDITÁVEL (rodadas v1-v3 do dev A). O que é VERIFICADO e o
que é DECLARADO, sem overclaim:

VERIFICADO (recomputado pelo artefato/host, não confiado):
- PÁGINAS contra o recibo (em compute_for_selection): cada página tem
  content_hash igual ao page_refs[i] do recibo (mesma função do B,
  engine.data.analysis_receipt.content_hash), count igual, janela dentro
  de effective_window, última vela <= cutoff_epoch, hash final ==
  final_content. Página de outra janela/conta/ingest NÃO passa;
- RESULT_DIGEST: sha256 canônico do result no envelope; o artefato
  re computa sobre o result RECEBIDO - alterar value depois do cálculo
  quebra o digest (result_tampered);
- RECEIPT_DIGEST: sha256 do recibo CANÔNICO COMPLETO (to_dict()/dict
  inteiro, janela/bars/hashes inclusos), não só metadados extraídos;
- cada campo do envelope (selection/round/account/agent/cutoff/símbolo/
  granularidade/candle_type por HA-ness) conferido contra o recibo;
- host_id: identificação do host esperado pode ser exigida pelo caller
  (expected_host); divergência = unexpected_host.

DECLARADO PELO CALLER (rotulado, NÃO provado):
- o envelope é METADADO TRANSPORTÁVEL, NÃO assinatura criptográfica: ele
  detecta inconsistência/adulteração dentro do host confiável; um host
  malicioso poderia forjar envelope+digests. origin marca
  cryptographic_signature=None explicitamente;
- entradas EXTERNAS: source/admission_policy/derived_from são declarações
  do caller. Admissão é ALLOWLIST (default-deny): fonte fora da lista do
  caller = inadmissible_source; datasets derivados (derived_from) precisam
  de TODOS os ancestrais admitidos; TimesFM/MiroFish (cortados por decisão
  do dono em 2026-11-08) são inadmissíveis em qualquer ponto da linhagem,
  inclusive reuso indireto - blacklist E allowlist, não substring sozinha;
- linhagem do collector: DEFAULT-DENY, sem depender do caller: recibo
  sem collector_lineage = missing_lineage, SEMPRE; linhagem contendo
  ferramenta cortada (TimesFM/MiroFish) = inadmissible_source, SEMPRE
  (prevalece sobre qualquer allowlist/argumento). A allowlist opcional
  (allowed_collector_lineage) só RESTRINGE mais;
- ranges/counts dos page_refs são CONFIADOS do recibo íntegro do runtime
  (pré-condição: recibo emitido pelo runtime, não adulterado); o que este
  módulo verifica é a consistência páginas<->hashes<->envelope<->recibo.

Sem ranking/vencedor (decision=None), determinístico, sem relógio.
"""

from __future__ import annotations

import math
from typing import Any, Mapping, Optional, Sequence

from engine.data.analysis_receipt import content_hash
from engine.data.selection_indicators import (
    INDICATOR_VERSION,
    SUPPORTED_CANDLE_TYPES,
    compute_over_pages,
)

SCHEMA_VERSION = "decision_artifact_v5"

# ferramentas cortadas do projeto (decisão do dono, 2026-11-08):
# inadmissíveis como fonte OU ancestral de dataset, em qualquer grafia
FORBIDDEN_SOURCES = ("timesfm", "mirofish")

_REQUIRED_INDICATOR_KEYS = {
    "indicator", "n", "version", "value", "bars_used", "bars_available",
    "granularity_s", "continuity", "symbol",
}
_ALLOWED_CONTINUITY = {"continuous", "page_local_only"}
_REQUIRED_RECEIPT_FIELDS = (
    "selection_id", "round_id", "proposed_by", "account_scope",
    "symbol", "cutoff_epoch",
)
_ENVELOPE_KEYS = (
    "selection_id", "receipt_digest", "round_id", "account_scope",
    "proposed_by", "cutoff_epoch", "candle_type", "symbol",
    "granularity_s", "indicator", "n", "indicator_version",
    "result_digest", "pages_digest", "host_id",
)
_NO_SIGNATURE = None  # envelope é metadado; assinatura não existe


class DecisionArtifactError(ValueError):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _field(obj: Any, name: str) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name)
    return getattr(obj, name, None)


def _finite_or_none(x: Any) -> Any:
    if x is None:
        return None
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        raise DecisionArtifactError("invalid_indicator_result")
    if not math.isfinite(x):
        raise DecisionArtifactError("invalid_indicator_result")
    return float(x)


def _strict_int_field(v: Any) -> bool:
    return not isinstance(v, bool) and isinstance(v, int)


def _receipt_plain(receipt: Any) -> dict:
    """Recibo canônico COMPLETO: to_dict() do dataclass do B ou o dict."""
    if isinstance(receipt, Mapping):
        return dict(receipt)
    to_dict = getattr(receipt, "to_dict", None)
    if callable(to_dict):
        return to_dict()
    raise DecisionArtifactError("invalid_selection_receipt")


def _receipt_digest_full(receipt: Any) -> str:
    """sha256 do recibo canônico inteiro (janela, page_refs, hashes, etc)."""
    return content_hash(_receipt_plain(receipt))


def _validated_receipt(receipt: Any, round_id: Optional[str],
                       proposed_by: Optional[str]) -> dict:
    if receipt is None:
        raise DecisionArtifactError("invalid_selection_receipt")
    got = {f: _field(receipt, f) for f in _REQUIRED_RECEIPT_FIELDS}
    for f, v in got.items():
        if v is None or (isinstance(v, str) and not v):
            raise DecisionArtifactError("incomplete_receipt")
    if round_id is not None and got["round_id"] != round_id:
        raise DecisionArtifactError("receipt_round_mismatch")
    if proposed_by is not None and got["proposed_by"] != proposed_by:
        raise DecisionArtifactError("receipt_agent_mismatch")
    for f in ("selection_id", "round_id", "proposed_by", "account_scope",
              "symbol"):
        if not isinstance(got[f], str):
            raise DecisionArtifactError("invalid_selection_receipt")
    cutoff = got["cutoff_epoch"]
    if not _strict_int_field(cutoff):
        raise DecisionArtifactError("invalid_selection_receipt")
    g = _field(receipt, "analysis_timeframe_s")
    if g is None:
        g = _field(receipt, "granularity_s")
    if g is None:
        raise DecisionArtifactError("incomplete_receipt")
    if not _strict_int_field(g) or g < 1:
        raise DecisionArtifactError("invalid_selection_receipt")
    ct = _field(receipt, "candle_type")
    # recibo é do B: rótulo verbatim ("standard_ohlc"/"heikin_ashi");
    # consistência é por HA-ness, não string
    if ct is not None and not isinstance(ct, str):
        raise DecisionArtifactError("invalid_selection_receipt")
    code_version = _field(receipt, "code_version")
    if code_version is not None and not isinstance(code_version, str):
        raise DecisionArtifactError("invalid_selection_receipt")
    # linhagem do collector: DEFAULT-DENY incondicional (dev A, v5) -
    # ausente = fora; ferramenta cortada na linhagem = fora, sempre
    lineage = _field(receipt, "collector_lineage")
    if (not isinstance(lineage, (list, tuple)) or not lineage
            or any(not isinstance(x, str) or not x for x in lineage)):
        raise DecisionArtifactError("missing_lineage")
    if any(any(f in x.lower() for f in FORBIDDEN_SOURCES) for x in lineage):
        raise DecisionArtifactError("inadmissible_source")
    return {
        "selection_id": got["selection_id"],
        "round_id": got["round_id"],
        "proposed_by": got["proposed_by"],
        "account_scope": got["account_scope"],
        "symbol": got["symbol"],
        "granularity_s": g,
        "cutoff_epoch": cutoff,
        "candle_type": ct,
        "code_version": code_version,
        "page_refs": _field(receipt, "page_refs"),
        "effective_window": _field(receipt, "effective_window"),
        "final_content": _field(receipt, "final_content"),
        "collector_lineage": _field(receipt, "collector_lineage"),
        "_receipt_obj": receipt,
    }


def _pages_digest(page_refs: Sequence[Mapping]) -> str:
    return content_hash([p["content_hash"] for p in page_refs])


def _verify_pages_against_receipt(pages: Sequence[Mapping], sel: Mapping) -> str:
    """Cada página precisa ser EXATAMENTE a servida no recibo: hash por
    página (função do B), count, janela efetiva e cutoff. Retorna o digest
    das páginas (== final_content do recibo)."""
    refs = sel["page_refs"]
    if not refs:
        raise DecisionArtifactError("unverifiable_pages")
    refs = list(refs)
    if len(pages) != len(refs):
        raise DecisionArtifactError("pages_receipt_mismatch")
    win = sel["effective_window"]
    if win is None or len(win) != 2 or not all(
            _strict_int_field(w) for w in win):
        raise DecisionArtifactError("unverifiable_pages")
    cutoff = sel["cutoff_epoch"]
    for page, ref in zip(pages, refs):
        if content_hash(page) != ref.get("content_hash"):
            raise DecisionArtifactError("pages_receipt_mismatch")
        start, end = ref.get("start_epoch"), ref.get("end_epoch")
        if not _strict_int_field(start) or not _strict_int_field(end):
            raise DecisionArtifactError("pages_receipt_mismatch")
        if start < win[0] or end > win[1] or end > cutoff:
            raise DecisionArtifactError("pages_receipt_mismatch")
    digest = _pages_digest(refs)
    final = sel["final_content"]
    if final is not None and final != digest:
        raise DecisionArtifactError("pages_receipt_mismatch")
    return digest


def _validated_result(result: Any) -> dict:
    if not isinstance(result, Mapping):
        raise DecisionArtifactError("invalid_indicator_result")
    if result.get("version") != INDICATOR_VERSION:
        raise DecisionArtifactError("indicator_version_mismatch")
    if _REQUIRED_INDICATOR_KEYS - set(result):
        raise DecisionArtifactError("invalid_indicator_result")
    if result["continuity"] not in _ALLOWED_CONTINUITY:
        raise DecisionArtifactError("invalid_indicator_result")
    name = result["indicator"]
    if not isinstance(name, str) or not name:
        raise DecisionArtifactError("invalid_indicator_result")
    n = result["n"]
    if not _strict_int_field(n) or n < 1:
        raise DecisionArtifactError("invalid_indicator_result")
    value = _finite_or_none(result["value"])
    used, avail = result["bars_used"], result["bars_available"]
    if (not _strict_int_field(used) or used < 0
            or not _strict_int_field(avail) or avail < 0 or used > avail):
        raise DecisionArtifactError("invalid_indicator_result")
    g = result["granularity_s"]
    if not _strict_int_field(g) or g < 1:
        raise DecisionArtifactError("invalid_indicator_result")
    sym = result["symbol"]
    if not isinstance(sym, str) or not sym:
        raise DecisionArtifactError("invalid_indicator_result")
    ct = result.get("candle_type")
    if ct is not None and ct not in SUPPORTED_CANDLE_TYPES:
        raise DecisionArtifactError("invalid_indicator_result")
    ind = {
        "indicator": name, "n": n, "value": value,
        "bars_used": used, "bars_available": avail,
        "granularity_s": g, "symbol": sym, "candle_type": ct,
        "continuity": result["continuity"],
        "derived_heikin_ashi": bool(result.get("derived_heikin_ashi")),
    }
    if result.get("values_per_page") is not None:
        ind["values_per_page"] = [
            {"page_first_epoch": pp.get("page_first_epoch"),
             "bars": pp.get("bars"), "value": pp.get("value")}
            for pp in result["values_per_page"]]
    return ind


def _validate_per_page(ind: Mapping, cutoff_epoch: int) -> None:
    per_page = ind.get("values_per_page")
    if per_page is None:
        return
    g = ind["granularity_s"]
    total = 0
    prev_epoch = None
    for pp in per_page:
        pb = pp["bars"]
        if not _strict_int_field(pb) or pb < 0:
            raise DecisionArtifactError("invalid_indicator_result")
        _finite_or_none(pp.get("value"))
        epoch = pp.get("page_first_epoch")
        if pb > 0:
            if not _strict_int_field(epoch):
                raise DecisionArtifactError("invalid_indicator_result")
            if prev_epoch is not None and epoch <= prev_epoch:
                raise DecisionArtifactError("invalid_indicator_result")
            prev_epoch = epoch
            if epoch + pb * g > cutoff_epoch:
                raise DecisionArtifactError("epoch_beyond_cutoff")
        total += pb
    if total != ind["bars_available"]:
        raise DecisionArtifactError("invalid_indicator_result")


def _check_continuity_consistency(ind: Mapping) -> None:
    ct, cont = ind["candle_type"], ind["continuity"]
    derived = ind["derived_heikin_ashi"]
    if derived or ct == "heikin_ashi":
        if not derived or cont != "page_local_only":
            raise DecisionArtifactError("envelope_contradiction")
    elif cont != "continuous":
        raise DecisionArtifactError("envelope_contradiction")


def compute_for_selection(receipt: Any, pages: Sequence[Mapping],
                          name: str, n: int) -> dict:
    """ENVELOPE DE CÁLCULO emitido pelo host junto ao cálculo.

    Verifica as páginas contra o recibo (hash por página, janela, cutoff)
    ANTES de calcular; devolve {"envelope", "result"} com digest do
    resultado. O envelope é metadado transportável, NÃO assinatura.
    """
    sel = _validated_receipt(receipt, None, None)
    pages_digest = _verify_pages_against_receipt(pages, sel)
    result = compute_over_pages(pages, name, n)
    ct = sel["candle_type"] or result.get("candle_type")
    code_version = sel["code_version"] or "unknown"
    envelope = {
        "selection_id": sel["selection_id"],
        "receipt_digest": _receipt_digest_full(receipt),
        "round_id": sel["round_id"],
        "account_scope": sel["account_scope"],
        "proposed_by": sel["proposed_by"],
        "cutoff_epoch": sel["cutoff_epoch"],
        "candle_type": ct,
        "symbol": sel["symbol"],
        "granularity_s": sel["granularity_s"],
        "indicator": name,
        "n": n,
        "indicator_version": INDICATOR_VERSION,
        "result_digest": content_hash(result),
        "pages_digest": pages_digest,
        "host_id": "compute_for_selection@%s" % code_version,
    }
    return {"envelope": envelope, "result": result}


def _validated_item(item: Any, sel: Mapping, expected_host: Optional[str],
                    allowed_external: frozenset) -> tuple:
    if not isinstance(item, Mapping):
        raise DecisionArtifactError("invalid_indicator_result")
    external = bool(item.get("external"))
    if external and "envelope" in item:
        raise DecisionArtifactError("ambiguous_origin")
    raw_result = item.get("result") if ("result" in item or external) else item
    result = _validated_result(raw_result)
    key = "%s:%d" % (result["indicator"], result["n"])
    if external:
        source = item.get("source")
        policy = item.get("admission_policy")
        derived_from = item.get("derived_from") or []
        if (not isinstance(source, str) or not source
                or not isinstance(policy, str) or not policy):
            raise DecisionArtifactError("missing_admission")
        if not isinstance(derived_from, (list, tuple)) or any(
                not isinstance(d, str) or not d for d in derived_from):
            raise DecisionArtifactError("missing_admission")
        # ALLOWLIST (default-deny): fonte e TODOS os ancestrais precisam
        # estar admitidos; cortados (TimesFM/MiroFish) nunca entram
        lineage = [source] + list(derived_from)
        for node in lineage:
            low = node.lower()
            if any(f in low for f in FORBIDDEN_SOURCES):
                raise DecisionArtifactError("inadmissible_source")
            if node not in allowed_external:
                raise DecisionArtifactError("inadmissible_source")
        origin = {"kind": "external_declared", "source": source,
                  "admission_policy": policy,
                  "derived_from": list(derived_from),
                  "verified": [],
                  "cryptographic_signature": _NO_SIGNATURE}
    else:
        env = item.get("envelope")
        if env is None:
            raise DecisionArtifactError("missing_envelope")
        if not isinstance(env, Mapping) or set(_ENVELOPE_KEYS) - set(env):
            raise DecisionArtifactError("invalid_envelope")
        for f in ("selection_id", "round_id", "account_scope",
                  "proposed_by", "symbol", "indicator", "indicator_version",
                  "receipt_digest", "result_digest", "pages_digest",
                  "host_id"):
            if not isinstance(env[f], str) or not env[f]:
                raise DecisionArtifactError("invalid_envelope")
        if not _strict_int_field(env["cutoff_epoch"]):
            raise DecisionArtifactError("invalid_envelope")
        if not _strict_int_field(env["n"]) or env["n"] < 1 \
                or env["n"] != result["n"]:
            raise DecisionArtifactError("invalid_envelope")
        # result adulterado depois do cálculo: digest não bate
        if content_hash(raw_result) != env["result_digest"]:
            raise DecisionArtifactError("result_tampered")
        # páginas do recibo precisam bater com as do cálculo
        refs = sel["page_refs"]
        if not refs:
            raise DecisionArtifactError("unverifiable_pages")
        if _pages_digest(list(refs)) != env["pages_digest"]:
            raise DecisionArtifactError("pages_receipt_mismatch")
        # cada campo do envelope contra o recibo DESTA entrada
        checks = (
            ("selection_id", sel["selection_id"]),
            ("round_id", sel["round_id"]),
            ("account_scope", sel["account_scope"]),
            ("proposed_by", sel["proposed_by"]),
            ("cutoff_epoch", sel["cutoff_epoch"]),
            ("symbol", sel["symbol"]),
            ("granularity_s", sel["granularity_s"]),
            ("receipt_digest", _receipt_digest_full(sel["_receipt_obj"])),
        )
        for f, expected in checks:
            if env[f] != expected:
                raise DecisionArtifactError("envelope_receipt_mismatch")
        if env["indicator"] != result["indicator"]:
            raise DecisionArtifactError("invalid_envelope")
        if env["indicator_version"] != INDICATOR_VERSION:
            raise DecisionArtifactError("indicator_version_mismatch")
        if expected_host is not None and env["host_id"] != expected_host:
            raise DecisionArtifactError("unexpected_host")
        ct = env["candle_type"]
        if ct is not None:
            if not isinstance(ct, str):
                raise DecisionArtifactError("invalid_envelope")
            ha_env = ct == "heikin_ashi"
            ha_res = (result["candle_type"] == "heikin_ashi"
                      or result["derived_heikin_ashi"])
            if ha_env != ha_res:
                raise DecisionArtifactError("envelope_contradiction")
            if result["candle_type"] is None and ct in SUPPORTED_CANDLE_TYPES:
                result["candle_type"] = ct
        origin = {"kind": "host_computed", "host_id": env["host_id"],
                  "receipt_digest": env["receipt_digest"],
                  "verified": ["envelope_fields", "receipt_digest",
                               "result_digest", "pages_vs_receipt"],
                  "cryptographic_signature": _NO_SIGNATURE}
    if (result["symbol"] != sel["symbol"]
            or result["granularity_s"] != sel["granularity_s"]):
        raise DecisionArtifactError("indicator_selection_mismatch")
    _check_continuity_consistency(result)
    _validate_per_page(result, sel["cutoff_epoch"])
    result["origin"] = origin
    return key, result


def build_decision_artifact(round_id: str,
                            entries: Sequence[Mapping],
                            *,
                            expected_host: Optional[str] = None,
                            allowed_external_sources: frozenset = frozenset(),
                            allowed_collector_lineage: Optional[frozenset] = None
                            ) -> dict:
    """Monta o artefato de comparação de um round.

    entries: um item por agente: proposed_by (str único), selection (recibo
    completo do runtime, com page_refs/effective_window para entradas
    host_computed), indicators (pares de compute_for_selection, ou externos
    com source+admission_policy[+derived_from]), pages_served opcional.
    allowed_external_sources: ALLOWLIST de fontes externas (default: NENHUMA
    admitida). allowed_collector_lineage: se fornecida, todo recibo precisa
    declarar collector_lineage contido nela.
    """
    if not isinstance(round_id, str) or not round_id:
        raise DecisionArtifactError("empty_round_id")
    if not entries:
        raise DecisionArtifactError("no_agents")

    agents = []
    absences = []
    seen_agents = set()
    account_scopes = set()
    for e in entries:
        if not isinstance(e, Mapping):
            raise DecisionArtifactError("invalid_entry")
        if e.get("round_id") is not None and e.get("round_id") != round_id:
            raise DecisionArtifactError("mixed_round_ids")
        who = e.get("proposed_by")
        if not isinstance(who, str) or not who:
            raise DecisionArtifactError("invalid_entry")
        if who in seen_agents:
            raise DecisionArtifactError("duplicate_agent")
        seen_agents.add(who)
        sel = _validated_receipt(e.get("selection"), round_id, who)
        account_scopes.add(sel["account_scope"])
        # allowlist do caller só RESTRINGE a linhagem (default-deny e
        # forbidden já aplicados em _validated_receipt)
        lineage = sel["collector_lineage"]
        if allowed_collector_lineage is not None and any(
                x not in allowed_collector_lineage for x in lineage):
            raise DecisionArtifactError("inadmissible_lineage")
        indicators = {}
        for item in e.get("indicators") or []:
            key, ind = _validated_item(item, sel, expected_host,
                                       frozenset(allowed_external_sources))
            if key in indicators:
                raise DecisionArtifactError("duplicate_indicator")
            indicators[key] = ind
            if ind["value"] is None:
                abs_rec = {"agent": who, "indicator": key,
                           "why": "value_none",
                           "bars_available": ind["bars_available"]}
                if "values_per_page" in ind:
                    abs_rec["why"] = "page_local_only"
                    abs_rec["per_page"] = ind["values_per_page"]
                absences.append(abs_rec)
        pages_served = e.get("pages_served")
        if pages_served is not None and (not _strict_int_field(pages_served)
                                         or pages_served < 0):
            raise DecisionArtifactError("invalid_entry")
        agents.append({
            "proposed_by": who,
            "selection_id": sel["selection_id"],
            "symbol": sel["symbol"],
            "granularity_s": sel["granularity_s"],
            "candle_type": sel["candle_type"],
            "cutoff_epoch": sel["cutoff_epoch"],
            "collector_lineage": (list(lineage) if isinstance(
                lineage, (list, tuple)) else lineage),
            "pages_served": pages_served,
            "indicators": indicators,
        })
    if len(account_scopes) > 1:
        raise DecisionArtifactError("mixed_account_scopes")

    all_keys = sorted({k for a in agents for k in a["indicators"]})
    for a in agents:
        for key in all_keys:
            if key not in a["indicators"]:
                absences.append({"agent": a["proposed_by"], "indicator": key,
                                 "why": "not_provided"})

    # comparação = justaposição rotulada por (nome, n); rótulos NÃO são
    # prova de comparabilidade (janelas/históricos podem diferir)
    comparisons = {}
    for key in all_keys:
        name, n_str = key.rsplit(":", 1)
        values, continuity, grans, candle, symbols, origins = {}, {}, {}, {}, {}, {}
        for a in agents:
            ind = a["indicators"].get(key)
            values[a["proposed_by"]] = ind["value"] if ind else None
            if ind:
                continuity[a["proposed_by"]] = ind["continuity"]
                grans[a["proposed_by"]] = ind["granularity_s"]
                candle[a["proposed_by"]] = ind["candle_type"]
                symbols[a["proposed_by"]] = ind["symbol"]
                origins[a["proposed_by"]] = ind["origin"]["kind"]
        comparisons[key] = {
            "indicator": name,
            "n": int(n_str),
            "agents": sorted(a["proposed_by"] for a in agents),
            "values": values,
            "all_present": all(v is not None for v in values.values()),
            "symbol_by_agent": symbols,
            "continuity_by_agent": continuity,
            "granularity_by_agent": grans,
            "candle_type_by_agent": candle,
            "origin_by_agent": origins,
            "same_symbol": len(set(symbols.values())) <= 1,
            "same_granularity": len(set(grans.values())) <= 1,
            "same_candle_type": len(set(candle.values())) <= 1,
        }

    agents.sort(key=lambda a: a["proposed_by"])
    absences.sort(key=lambda x: (x["agent"], x["indicator"]))
    return {
        "schema_version": SCHEMA_VERSION,
        "indicator_version": INDICATOR_VERSION,
        "round_id": round_id,
        "account_scope": next(iter(account_scopes)),
        "agent_count": len(agents),
        "agents": agents,
        "comparisons": comparisons,
        "absences": absences,
        "decision": None,  # decidido fora deste módulo (orquestrador/B)
    }
