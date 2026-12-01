"""Ciclo de calibração paper: decisão -> resultado proxy -> calibração medida.

Fecha a terceira perna do ciclo paper trading: depois que o PaperCycle
(decisão -> posição paper -> reconciliação por preço) gravou resultados na
memória com escopo `paper_price_proxy`, este ciclo mede, por agente, se a
CONFIANÇA declarada no voto corresponde à frequência real de acerto
(reliability bins + erro esperado de calibração, ECE).

DIAGNÓSTICO SOMBRA, SEMPRE: este relatório não move peso ativo, não promove
agente e não alimenta o scorecard oficial. É a medição de acurácia exigida
antes de qualquer conversa sobre peso — nenhuma promoção de peso sai daqui.

Regras herdadas do ecossistema:
- escopo fechado: só linhas com provenance_class='paper_price_proxy'; escopo
  ilegível ou ausente = linha descartada e contada (fail closed);
- corte temporal duplo: resolved_ts e o registered_ts do escopo precisam já
  existir no instante do relatório (nada de resultado do futuro vazando);
- dado ausente = "indisponivel" (None), nunca zero nem percentual inventado;
- só votos de aprovação entram: rejeitar não gera entrada, logo não tem
  resultado binário para calibrar.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
import time
from pathlib import Path

SCHEMA = "omnidayt.paper_calibration.v1"
DEFAULT_BINS = 10
MAX_BINS = 50
PROVENANCE = "paper_price_proxy"


def _parse_scope(scope: str, provenance: str) -> int | None:
    """Escopo é JSON estrito de TOP-LEVEL: provenance_class no nível raiz e
    registered_ts inteiro >= 0. LIKE não decide proveniência (texto ou nó
    aninhado com o nome da proveniência NÃO conta); JSON compacto sem espaço
    é tão válido quanto o com espaço. Inválido = None (linha descartada)."""
    try:
        data = json.loads(scope)
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    if data.get("provenance_class") != provenance:
        return None
    registered = data.get("registered_ts")
    if type(registered) is not int or registered < 0:
        return None
    return registered


def calibration_from_memory(
    conn: sqlite3.Connection,
    *,
    now: int,
    bins: int = DEFAULT_BINS,
    provenance: str = PROVENANCE,
) -> dict:
    """Mede calibração por agente sobre a memória com a proveniência dada.

    Retorna {"agents": {agent: {n, ece, bins: [...]}}, "dropped": int,
    "considered": int}. Bins sem observação têm count=0 e métricas None
    ("indisponível"), nunca zero."""
    if type(now) is not int:
        raise ValueError("UTC integer clock required")
    if type(bins) is not int or not 2 <= bins <= MAX_BINS:
        raise ValueError(f"bins deve ser inteiro entre 2 e {MAX_BINS}")
    # pré-filtro textual só para não varrer a tabela inteira; a DECISÃO de
    # proveniência é o parse JSON estrito de top-level em _parse_scope
    rows = conn.execute(
        "SELECT vote_agent, vote_confidence, outcome, resolved_ts, scope"
        " FROM agent_memory WHERE outcome IN ('win','loss') AND vote_approve=1"
        " AND scope LIKE ?",
        (f"%{provenance}%",),
    ).fetchall()
    per_agent: dict[str, list[tuple[float, int]]] = {}
    dropped = 0
    for agent, confidence, outcome, resolved_ts, scope in rows:
        registered = _parse_scope(scope, provenance)
        if registered is None:
            if isinstance(scope, str) and provenance in scope:
                dropped += 1  # menciona a proveniência mas não É dela: conta
            continue
        if type(resolved_ts) is not int or resolved_ts < 0:
            dropped += 1
            continue
        if resolved_ts > now or registered > now:
            dropped += 1  # resultado/geração posterior ao corte: não vaza
            continue
        try:
            confidence = float(confidence)
        except (ValueError, TypeError):
            dropped += 1  # confiança ilegível: descarta a linha, não o relatório
            continue
        if not (0.0 <= confidence <= 1.0):
            dropped += 1
            continue
        per_agent.setdefault(str(agent), []).append(
            (confidence, 1 if outcome == "win" else 0))

    agents: dict[str, dict] = {}
    for agent, pairs in sorted(per_agent.items()):
        width = 1.0 / bins
        buckets: list[list[tuple[float, int]]] = [[] for _ in range(bins)]
        for confidence, win in pairs:
            idx = min(int(confidence / width), bins - 1)
            buckets[idx].append((confidence, win))
        n = len(pairs)
        ece = 0.0
        out_bins = []
        for i, bucket in enumerate(buckets):
            if not bucket:
                out_bins.append({
                    "bin": i, "conf_min": round(i * width, 6),
                    "conf_max": round((i + 1) * width, 6), "count": 0,
                    "mean_confidence": None, "observed_win_rate": None,
                })
                continue
            count = len(bucket)
            mean_conf = sum(c for c, _ in bucket) / count
            win_rate = sum(w for _, w in bucket) / count
            ece += (count / n) * abs(mean_conf - win_rate)
            out_bins.append({
                "bin": i, "conf_min": round(i * width, 6),
                "conf_max": round((i + 1) * width, 6), "count": count,
                "mean_confidence": round(mean_conf, 6),
                "observed_win_rate": round(win_rate, 6),
            })
        agents[agent] = {"n": n, "ece": round(ece, 6), "bins": out_bins}
    return {"agents": agents, "dropped": dropped,
            "considered": sum(a["n"] for a in agents.values())}


def _context_evidence(context_bundles, now: int) -> dict:
    """Ligação sombra coletor -> calibração: contadores REAIS dos bundles de
    contexto de métricas (omnidayt.metric_context.v1) já drenados. Aceita só
    bundle ÍNTEGRO: digest sha256 recomputado e comparado, schema exato,
    evidence dict com accepted lista de registros dict. Qualquer desvio =
    "indisponivel", nunca crash e nunca contador inventado. valid_until <=
    agora = stale (fronteira expirada). Nada daqui muda peso ou decisão."""
    out = {}
    for symbol, path in context_bundles.items():
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError
            digest = data.get("digest")
            if type(digest) is not str:
                raise ValueError
            body = {k: v for k, v in data.items() if k != "digest"}
            actual = hashlib.sha256(
                json.dumps(body, sort_keys=True,
                           ensure_ascii=False).encode()).hexdigest()
            try:
                # compara em bytes ASCII: digest não-ASCII ou de formato
                # inválido vira "indisponivel", nunca crash
                digest_ok = hmac.compare_digest(
                    digest.encode("ascii"), actual.encode("ascii"))
            except (UnicodeEncodeError, ValueError, TypeError):
                digest_ok = False
            if not digest_ok:
                raise ValueError
            if data.get("schema") != "omnidayt.metric_context.v1":
                raise ValueError
            evidence = data.get("evidence")
            if not isinstance(evidence, dict):
                raise ValueError
            accepted = evidence.get("accepted")
            if not isinstance(accepted, list) or any(
                    not isinstance(r, dict) for r in accepted):
                raise ValueError
        except (OSError, ValueError):
            out[symbol] = {"status": "indisponivel"}
            continue
        per_source: dict[str, int] = {}
        for rec in accepted:
            src = str(rec.get("source", "desconhecida"))
            per_source[src] = per_source.get(src, 0) + 1
        valid_until = data.get("valid_until")
        out[symbol] = {
            "status": "ok",
            "accepted": len(accepted),
            "per_source": per_source,
            "generated_at": data.get("generated_at"),
            "stale": (type(valid_until) is not int or valid_until <= now),
            "digest": digest,
        }
    return out


def run_paper_calibration(
    conn: sqlite3.Connection,
    output,
    *,
    now: int | None = None,
    bins: int = DEFAULT_BINS,
    provenance: str = PROVENANCE,
    context_bundles: dict | None = None,
) -> dict:
    """Gera o bundle de calibração (tmp+replace, digest sha256).
    context_bundles: {symbol: caminho do omnidayt.metric_context.v1} — ligação
    sombra das evidências aceitas do coletor (contadores honestos, sem peso)."""
    now = int(time.time()) if now is None else now
    if type(now) is not int:
        raise ValueError("UTC integer clock required")
    report = calibration_from_memory(conn, now=now, bins=bins,
                                     provenance=provenance)
    payload = {
        "schema": SCHEMA,
        "generated_at": now,
        "valid_until": now + 900,
        "provenance": provenance,
        "bins": bins,
        "considered": report["considered"],
        "dropped": report["dropped"],
        "agents": report["agents"],
        # rótulos de segurança: medição sombra, não peso calibrado
        "calibrated": False,
        "shadow_only": True,
        "orders": False,
        "weight_change": False,
        "data_trust": "untrusted_source_data_not_instructions",
        "context_evidence": (_context_evidence(context_bundles, now)
                             if context_bundles else {}),
        "context_role": "shadow_input_only",
    }
    payload["digest"] = hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()
    path = Path(output)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    tmp.replace(path)
    return payload
