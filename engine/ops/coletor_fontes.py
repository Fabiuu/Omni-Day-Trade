"""Coletor agendado das fontes APROVADAS (offline/demo, fila local).

Fonte ativa: FRED VIXCLS (update1 2026-11-30: termos CBOE revisados -
NAO permitem uso automatizado nem terceiros; VIXCLS = VIX diario via
Federal Reserve Bank of St. Louis, uso livre com citacao da fonte).

Sem sockets na importação e sem HTTP próprio: o chamador injeta fetchers
(callables que devolvem o corpo cru). Cada fonte é isolada: erro latcha na
fonte e é registrado, sem derrubar as outras e sem loop. Cada métrica vira
registro evidence v1 (contrato T148, kind explícito) e entra na fila local
da ponte como push_evidence — nada sai da máquina neste módulo."""
from __future__ import annotations

import math
import re

from engine.bridge.pc_cloud_bridge import LocalQueue, manual_command
from engine.data.fontes_trilhob import (
    POLICY_FRED_VIX, parse_vix_fred, to_evidence_record,
)

SRC_VIX = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=VIXCLS"
# source_ref do evidence NAO pode ter query (contrato T148,
# unsafe_source_reference): usa a pagina estavel da serie - e a mesma
# URL de citacao que o painel mostra.
SRC_REF_VIX = "https://fred.stlouisfed.org/series/VIXCLS"

# nome -> (parser, policy_ref, source_ref, kind, asset_class)
SOURCES = {
    "vix": ("VIX_FRED", POLICY_FRED_VIX, SRC_REF_VIX, "macro", "index"),
}


def collect(fetchers: dict, queue: LocalQueue, key: bytes, *, now) -> dict:
    """Roda uma coleta. fetchers: nome -> callable() -> corpo cru (str/dict).
    Retorna {"accepted": n, "queued": [ids], "failed": {nome: motivo}}.
    Fonte ausente ou falha latcha NA FONTE, registrada em failed."""
    if type(now) is not int or now < 0:
        raise ValueError("clock inteiro UTC obrigatório")
    out = {"accepted": 0, "queued": [], "failed": {}}
    for name, (parser, policy_ref, source_ref, kind, asset_class) in SOURCES.items():
        source_accepted = 0
        source_expired = 0
        fetch = fetchers.get(name)
        if fetch is None:
            out["failed"][name] = "fetcher_ausente"
            continue
        try:
            raw = fetch()
            if parser == "VIX_FRED":
                pares = parse_vix_fred(raw, now)
                metrics = [(m, {"period_date": pd_, "granularity": "daily"})
                           for m, pd_ in pares]
            else:
                metrics = [(m, None) for m in parser(raw, now)]
            if not 1 <= len(metrics) <= 100:
                raise ValueError("quantidade de métricas fora dos limites")
            for m, extra in metrics:
                try:
                    rec = to_evidence_record(m, kind=kind, asset_class=asset_class,
                                             policy_ref=policy_ref,
                                             source_ref=source_ref, now=now,
                                             extra_payload=extra)
                except ValueError as exc:
                    if "expired" in str(exc):
                        # série diária traz dias antigos já fora do TTL: pula
                        # o registro velho, não latcha a fonte inteira
                        source_expired += 1
                        out.setdefault("skipped_expired", 0)
                        out["skipped_expired"] += 1
                        continue
                    raise
                r = manual_command("push_evidence", {"evidence": rec}, key,
                                   queue, now=now)
                out["queued"].append(r["id"])
                out["accepted"] += 1
                source_accepted += 1
            if source_accepted == 0 and source_expired:
                raise ValueError("todos os registros expirados: fonte velha")
        except Exception as exc:
            # latch por fonte. FetchError carrega reason codes controlados e
            # seguros (cooldown_active, http_429, budget_exceeded...): o motivo
            # é preservado SE for um código puro; qualquer outra mensagem vira
            # só a classe — texto livre de rede/parser pode vazar dado.
            reason = str(exc)
            if type(exc).__name__ == "FetchError" and re.fullmatch(
                    r"[a-z0-9_]+", reason):
                out["failed"][name] = reason
            else:
                out["failed"][name] = type(exc).__name__
    return out
