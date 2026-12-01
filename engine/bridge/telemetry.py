"""Contrato de telemetria PC->nuvem para o painel (frente F, patch 4).
Somente leitura, lista BRANCA estrita: campo desconhecido, tipo errado,
excesso de tamanho ou texto parecido com segredo/URL rejeita o snapshot
inteiro. Módulo puro. Use em contract.build_batch(snapshot=...) depois de
validate_snapshot() == None."""
from __future__ import annotations

import math
import re

from engine.bridge import contract

# TOP_FIELDS v1 (compatibilidade)
TOP_FIELDS_V1 = {"engine_state", "mode", "stop_all_active", "uptime_s",
                 "last_activity_age_s", "services", "pc", "usage",
                 "demo_entries", "news", "errors"}
# TOP_FIELDS v4 (estrita) - news REMOVIDO, adicionados campos v4 obrigatórios/opcionais
TOP_FIELDS_V4 = {"engine_state", "mode", "stop_all_active", "uptime_s",
                 "last_activity_age_s", "services", "pc", "usage",
                 "demo_entries", "errors",
                 "boot_id", "seq", "acq_age_s",
                 "stop", "agents", "results", "sources"}
ENGINE_STATES = {"RUNNING", "STOPPED", "STARTING", "UNKNOWN"}
SERVICE_STATES = {"ok", "stale", "down", "unknown"}
SERVICE_FIELDS = {"ws_connected": bool, "deriv_ticks": SERVICE_STATES,
                  "deriv_candles": SERVICE_STATES,
                  "rss_sentiment": SERVICE_STATES,
                  "economic_calendar": SERVICE_STATES,
                  "market_context": SERVICE_STATES}
ENTRY_STATUS = {"open", "won", "lost", "sold", "unknown"}
MAX_ENTRIES, MAX_NEWS, MAX_ERRORS = 50, 20, 20
# Limites v4 para sources/agents/results
MAX_SOURCES = 10
MAX_AGENTS = 10
MAX_RESULTS = 10
MAX_SOURCE_BYTES = 2048  # bytes totais aproximados para sources
MAX_AGENT_BYTES = 4096
MAX_RESULT_BYTES = 2048
# REPRO teto total (dev A 18:05; so na v4, v1 intacta): teto aproximado do snapshot
MAX_SNAPSHOT_BYTES = 16384
_SECRETISH = re.compile(r"[A-Za-z0-9_\-+/=]{32,}")
_CODE = re.compile(r"^[a-z0-9_]{1,40}$")


def _num(v, lo=0, hi=None) -> bool:
    return (type(v) in (int, float) and math.isfinite(v) and v >= lo
            and (hi is None or v <= hi))


def _finite(v) -> bool:
    """math.isfinite sem excecao: int gigante/overflow => False (rejeicao)."""
    try:
        return math.isfinite(float(v))
    except (OverflowError, ValueError, TypeError):
        return False


def _int(v, lo=0) -> bool:
    return type(v) is int and v >= lo


def _text(v, n) -> bool:
    return (isinstance(v, str) and 0 < len(v) <= n and "://" not in v
            and not _SECRETISH.search(v) and "\x00" not in v)


def _only(d, fields) -> bool:
    return isinstance(d, dict) and set(d) <= set(fields)


def _validate_v1(s, *, allow_extra_fields: bool = False, skip_v4_fields: bool = False) -> str | None:
    """Validação v1 original (extraída para manter comportamento idêntico).
    
    Args:
        s: snapshot a validar
        allow_extra_fields: se True, não falha em campos fora de TOP_FIELDS_V1
            (usado quando v4=True para permitir campos v4 no topo).
        skip_v4_fields: se True, pula validação de demo_entries, news, errors
            (usado quando v4=True pois v4 tem validação própria mais estrita).
    """
    if not isinstance(s, dict):
        return "unknown_field"
    # v1 usa TOP_FIELDS_V1; v4 passa allow_extra_fields=True
    if not allow_extra_fields and not _only(s, TOP_FIELDS_V1):
        return "unknown_field"
    # find_forbidden: só executa no modo v1 puro. No v4, a validação v4
    # faz sua própria verificação de chaves proibidas (_check_forbidden_keys).
    if not skip_v4_fields and contract.find_forbidden(s):
        return "forbidden_content"
    if "engine_state" in s and s["engine_state"] not in ENGINE_STATES:
        return "engine_state"
    if "mode" in s and s["mode"] != "DEMO":
        return "mode"
    if "stop_all_active" in s and type(s["stop_all_active"]) is not bool:
        return "stop_all_active"
    if "uptime_s" in s and not _int(s["uptime_s"]):
        return "uptime_s"
    if "last_activity_age_s" in s and not _num(s["last_activity_age_s"]):
        return "last_activity_age_s"
    sv = s.get("services", {})
    if not _only(sv, SERVICE_FIELDS):
        return "services"
    for k, v in sv.items():
        if (type(v) is not bool) if SERVICE_FIELDS[k] is bool \
                else (v not in SERVICE_FIELDS[k]):
            return "services"
    pc = s.get("pc", {})
    if not _only(pc, {"cpu_pct", "ram_mb", "queue_pending"}):
        return "pc"
    if (("cpu_pct" in pc and not _num(pc["cpu_pct"], 0, 100))
            or ("ram_mb" in pc and not _int(pc["ram_mb"]))
            or ("queue_pending" in pc and not _int(pc["queue_pending"]))):
        return "pc"
    us = s.get("usage", {})
    if not _only(us, {"ai_calls_today", "ai_calls_limit"}) or any(
            not _int(v) for v in us.values()):
        return "usage"
    
    # demo_entries, news, errors: só valida v1 se NÃO for v4
    if not skip_v4_fields:
        entries = s.get("demo_entries", [])
        if not isinstance(entries, list) or len(entries) > MAX_ENTRIES:
            return "demo_entries"
        for e in entries:
            if (not _only(e, {"contract_id", "symbol", "direction", "stake",
                              "opened_at", "status", "profit"})
                    or not _int(e.get("contract_id", -1))
                    or not _text(e.get("symbol"), 16)
                    or e.get("direction") not in {"CALL", "PUT"}
                    or not _num(e.get("stake", -1))
                    or not _int(e.get("opened_at", -1))
                    or e.get("status") not in ENTRY_STATUS
                    or ("profit" in e and not _num(e["profit"], -1e9, 1e9))):
                return "demo_entries"
        news = s.get("news", [])
        if not isinstance(news, list) or len(news) > MAX_NEWS:
            return "news"
        for n in news:
            if (not _only(n, {"source", "title", "published_at"})
                    or not _text(n.get("source"), 40)
                    or not _text(n.get("title"), 140)
                    or not _int(n.get("published_at", -1))):
                return "news"
        errs = s.get("errors", [])
        if not isinstance(errs, list) or len(errs) > MAX_ERRORS:
            return "errors"
        for e in errs:
            if (not _only(e, {"ts", "code", "message"}) or not _int(e.get("ts", -1))
                    or not isinstance(e.get("code"), str)
                    or not _CODE.match(e["code"])
                    or not _text(e.get("message"), 140)):
                return "errors"
    
    return None


# v4 opt-in: campos e validações adicionais (PROPOSTA v2/v3 -> v4)
# Gate False; REAL PROIBIDO. Nada enviado/persistido: validador puro, offline.
# A v4 NÃO altera comportamento v1: chame validate_snapshot(s, v4=False) ou
# sem argumento para validar só v1. Com v4=True, aplica regras v4 INTEGRALMENTE
# (qualquer falha => snapshot inteiro rejeitado). Regex _SECRETISH é HEURÍSTICA
# e NÃO prova ausência de segredo; documentado aqui por exigência do contrato.
#
# Regras v4 (além da v1):
# - boot_id (str, 1..64, alfanumérico/_/-): identidade do boot do engine
# - seq (int >= 0): sequência monotônica dentro do boot
# - acq_age_s (float >= 0, finito): idade de aquisição no envio (relógio monotônico)
# - stop (dict opcional): state/enum, epoch (int), pending (bool) — só quando contrato STOP existe
# - agents (list opcional): source enum, n_samples int>=0, method_version OMITIDO (dev A 10/11),
#     label in {"calibrated","manual/override"}, calibrated bool; calibrated=True SEMPRE REJEITADO até contrato medido verificável
# - results (dict opcional): por currency: count, won, lost, profit (float, finito), currency (str 3 letras); profit ausente = INDISPONÍVEL (nunca 0); não agregar moedas; wins+losses <= count
# - sources (dict opcional): por fonte: health in {"ok","stale","down","unknown"}, acq_age_s (float>=0, finito) — chaves em allowlist, sem payload bruto, limites de itens/bytes
# - demo_entries: contract_id vira ordinal opaco (str "ordem #N") — NÃO inteiro bruto; sem campos de conta; currency OBRIGATÓRIA quando há stake/profit
# - errors: code DEVE estar em ERROR_MESSAGES; message DEVE ser igual a ERROR_MESSAGES[code] (somente code+message da tabela)
# - news: REMOVIDO por padrão (v4 não aceita news); se presente => rejeição
# - PROIBIDO: tokens, texto livre, conta identificável, contract_id bruto, news, dado licenciado
# - bool REJEITADO em campos numéricos (type(v) is int/float, não isinstance)
# - Enums/tabela fixa: campo fora do vocabulário => rejeição
# - TETO TOTAL v4: snapshot <= MAX_SNAPSHOT_BYTES medido SEM serializar;
#   tipo nao-JSON => "unsupported_type", profundidade > 10 => "depth_exceeded"
# - received_at NÃO validado aqui (lado servidor); retransmissão não rejuvenesce
# - boot_id desconhecido: CLASSIFICADO apenas (validador não ativa/rejuvenesce estado)
# - Validação de TIPO antes de qualquer operação (regex, enum, etc.) — rejeição estruturada, nunca exceção crua

# Enums fixos v4
BOOT_ID_PATTERN = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")
AGENT_SOURCES = {"rss", "economic", "market_context", "technical", "sentiment", "manual"}
# AGENT_METHOD_VERSIONS: NÃO usar enums inventados (v1/v2/v3). Método real vem de contrato medido.
# Enquanto não houver contrato, calibrated=True é SEMPRE rejeitado.
# method_version: OMITIDO nesta entrega (dev A 10/11) — presenca rejeita o agente.
# dev A 10/11 (achado 2): "calibrated" REMOVIDO nesta entrega — aceitos
# apenas "manual/override" e o rotulo explicito "uncalibrated"
AGENT_LABELS = {"manual/override", "uncalibrated"}
# STOP_STATES: "armed"/"rearme" são vocabulário inventado — não usar.
# Estado real de stop vem de contrato. Enquanto não houver, omitir stop.
STOP_STATES = {"RUN", "STOPPED_SIGNED", "STOPPED_LOCAL", "UNKNOWN"}
ERROR_MESSAGES = {
    "ws_timeout": "sem tick por 30 s",
    "candle_gap": "lacuna em velas",
    "auth_fail": "falha de autorização",
    "rate_limit": "limite de taxa excedido",
    "parse_error": "erro de parse",
    "internal_error": "erro interno",
    "config_error": "erro de configuração",
    "network_error": "erro de rede",
    "data_stale": "dado desatualizado",
    "validation_error": "erro de validação",
}
# Sources allowlist (fontes conhecidas)
SOURCE_ALLOWLIST = {"rss", "economic", "market_context", "technical", "sentiment", "manual", "deriv_ticks", "deriv_candles", "rss_sentiment", "economic_calendar"}
SOURCE_HEALTH = {"ok", "stale", "down", "unknown"}
CURRENCY_PATTERN = re.compile(r"^[A-Z]{3}$")
# ordinal opaco por boot: "ordem #N" onde N >= 1 (não aceita #0)
ORDINAL_PATTERN = re.compile(r"^ordem #(?:[1-9]\d*)$")


def _check_forbidden_keys(obj, depth=0) -> str | None:
    """Verifica recursivamente chaves proibidas no payload.
    
    Retorna:
        "forbidden_key" se chave proibida encontrada
        "depth_exceeded" se limite de profundidade (10) excedido
        None se ok
    """
    forbidden_keys = {"account", "loginid", "user_id", "account_id", "is_virtual", "real", "token", "tokens", "secret", "secrets",
                      "password", "senha", "apikey", "private", "credential", "credentials",
                      "cookie", "cookies", "session", "shell", "exec", "cmd", "url", "path", "file", "authorize",
                      "contract_id", "raw_feed", "licensed_data", "cmc_data", "cboe_data"}
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(k, str) and k.lower() in forbidden_keys:
                return "forbidden_key"
        # Only recurse deeper if depth < 10 (bounded depth ceiling)
        if depth < 10:
            for v in obj.values():
                bad = _check_forbidden_keys(v, depth + 1)
                if bad:
                    return bad
        else:
            # Depth limit exceeded: reject explicitly instead of silently ignoring
            return "depth_exceeded"
    elif isinstance(obj, list):
        # Only recurse deeper if depth < 10 (bounded depth ceiling)
        if depth < 10:
            for v in obj:
                bad = _check_forbidden_keys(v, depth + 1)
                if bad:
                    return bad
        else:
            # Depth limit exceeded: reject explicitly instead of silently ignoring
            return "depth_exceeded"
    return None


def _measure_json_bytes(obj, depth=0, budget=None):
    """Mede bytes de estrutura JSON SEM serializar (fails closed, conservador).

    Retorna (bytes, None) se ok, ou (None, motivo): "unsupported_type" para
    tipo nao-JSON, "depth_exceeded" acima de 10 niveis. Tipo e profundidade
    verificados ANTES de medir. Strings contam aspas e escapes: o comprimento
    e o exato de json.dumps(compacto, ensure_ascii=False) — dev A 10/11
    (achado 3): o contador anterior ignorava aspas e SUBESTIMAVA o teto.
    int gigante medido por digitos (bit_length), sem str().
    budget: aborta a contagem cedo ao passar do limite (dev A 10/11), retornando
    um valor > budget (chamadores so comparam com o teto).
    String com surrogado solto (invalida em JSON) rejeita com
    "unsupported_type" ANTES de medir, sem replace silencioso (dev A 10/11).
    """
    if budget is None:
        budget = MAX_SNAPSHOT_BYTES + 1
    if depth > 10:
        return None, "depth_exceeded"
    if obj is None or type(obj) is bool:
        return 5, None
    if type(obj) is int:
        return max(2, obj.bit_length() // 3 + 2), None
    if type(obj) is float:
        return 24, None
    if isinstance(obj, str):
        # dev A 10/11 (achado 4): surrogado solto (ex.: via json.loads de
        # escape \ud800) nao e texto JSON valido — rejeita ANTES de medir,
        # sem substituir conteudo (encode estrito, nunca "replace")
        try:
            enc = obj.encode("utf-8")
        except UnicodeEncodeError:
            return None, "unsupported_type"
        if len(enc) + 2 > budget:
            return budget + 1, None  # abort cedo: limite inferior ja estoura
        # comprimento JSON exato: aspas + escapes por caractere
        total = 2
        for ch in obj:
            o = ord(ch)
            if ch in '"\\' or ch in '\n\r\t\x08\x0c':
                total += 2
            elif o < 0x20:
                total += 6  # \uXXXX
            else:
                total += len(ch.encode("utf-8"))
        return total, None
    if isinstance(obj, list):
        total = 2
        for v in obj:
            n, err = _measure_json_bytes(v, depth + 1, budget - total)
            if err:
                return None, err
            total += n + 1
            if total > budget:
                return total, None  # abort cedo
        return total, None
    if isinstance(obj, dict):
        total = 2
        for k, v in obj.items():
            if not isinstance(k, str):
                return None, "unsupported_type"
            nk, e1 = _measure_json_bytes(k, depth + 1, budget - total)
            if e1:
                return None, e1
            total += nk
            if total > budget:
                return total, None  # abort cedo
            nv, e2 = _measure_json_bytes(v, depth + 1, budget - total)
            if e2:
                return None, e2
            total += nv + 2
            if total > budget:
                return total, None  # abort cedo
        return total, None
    return None, "unsupported_type"


def _validate_v4_fields(s: dict) -> str | None:
    """Validação estrita v4. Retorna motivo curto ou None se ok."""
    # REPRO 7: Validação de TIPO antes de qualquer operação — rejeição estruturada
    if not isinstance(s, dict):
        return "unknown_field"
    # REPRO teto total (dev A 18:05, refinado 10/11): medicao SEM serializar;
    # tipo/profundidade invalida rejeita com motivo explicito ANTES de medir
    snap_bytes, snap_err = _measure_json_bytes(s)
    if snap_err:
        return snap_err
    if snap_bytes > MAX_SNAPSHOT_BYTES:
        return "snapshot_too_large"

    # REPRO 1 / news: v4 proíbe explicitamente a chave "news" (removida da v4)
    # Verificar ANTES da allowlist TOP_FIELDS_V4 para retornar erro específico
    if "news" in s:
        return "news_forbidden_v4"

    # PRIMEIRO: verifica chaves proibidas em TODO o snapshot (recursivamente, com teto de profundidade)
    # Isso garante que token, account, etc. são rejeitados com "forbidden_key" mesmo
    # se estiverem em chaves fora da allowlist do nível superior.
    bad = _check_forbidden_keys(s)
    if bad:
        return bad

    # DEPOIS: allowlist estrita TOP v4 — qualquer chave top-level fora da allowlist => rejeição integral
    if not _only(s, TOP_FIELDS_V4):
        return "unknown_field"

    # REPRO comuns (dev A 10/11, achado 1): a v4 reusa _validate_v1 nos campos
    # comuns, que nao tem guards de tipo — pre-validar aqui (so na v4) para
    # nunca derrubar: engine_state=[], services.deriv_ticks=[], cpu_pct gigante.
    # A v1 default segue intacta.
    if "engine_state" in s and (not isinstance(s["engine_state"], str)
                                or s["engine_state"] not in ENGINE_STATES):
        return "engine_state"
    if "last_activity_age_s" in s:
        laa = s["last_activity_age_s"]
        if type(laa) not in (int, float) or not _finite(laa) or laa < 0:
            return "last_activity_age_s"
    sv4 = s.get("services", {})
    if not _only(sv4, SERVICE_FIELDS):
        return "services"
    for sk, svv in sv4.items():
        if SERVICE_FIELDS[sk] is bool:
            if type(svv) is not bool:
                return "services"
        elif not isinstance(svv, str) or svv not in SERVICE_FIELDS[sk]:
            return "services"
    pc4 = s.get("pc", {})
    if not _only(pc4, {"cpu_pct", "ram_mb", "queue_pending"}):
        return "pc"
    if "cpu_pct" in pc4:
        cpu = pc4["cpu_pct"]
        if type(cpu) not in (int, float) or not _finite(cpu) or cpu < 0 or cpu > 100:
            return "pc"
    if "ram_mb" in pc4 and not _int(pc4["ram_mb"]):
        return "pc"
    if "queue_pending" in pc4 and not _int(pc4["queue_pending"]):
        return "pc"
 
    # Campos obrigatórios v4
    if "boot_id" not in s:
        return "boot_id_missing"
    if "seq" not in s:
        return "seq_missing"
    if "acq_age_s" not in s:
        return "acq_age_s_missing"
 
    # boot_id: string, padrão alfanumérico/_/- — REPRO 3: usar fullmatch, validar tipo antes
    boot_id = s["boot_id"]
    if not isinstance(boot_id, str):
        return "boot_id"
    if not BOOT_ID_PATTERN.fullmatch(boot_id):
        return "boot_id"
 
    # seq: int >= 0 (type exato, não bool) — REPRO 7: validar tipo antes
    seq = s["seq"]
    if type(seq) is not int or seq < 0:
        return "seq"
 
    # acq_age_s: float/int >= 0, finito (type exato, não bool) — REPRO 7: validar tipo antes
    acq_age = s["acq_age_s"]
    if type(acq_age) not in (int, float) or not _finite(acq_age) or acq_age < 0:
        return "acq_age_s"
 
    # stop: opcional, mas se presente => estrutura completa OU omitir — REPRO 5
    if "stop" in s:
        stop = s["stop"]
        if not isinstance(stop, dict):
            return "stop"
        # REPRO 5: stop vazio ou parcial => rejeição. Exigir campos completos se presente.
        if not stop:
            return "stop"  # stop vazio não permitido
        if not _only(stop, {"state", "epoch", "pending"}):
            return "stop"
        # Todos os 3 campos obrigatórios se stop presente
        if "state" not in stop or "epoch" not in stop or "pending" not in stop:
            return "stop"
        if type(stop["state"]) is not str or stop["state"] not in STOP_STATES:
            return "stop"
        if type(stop["epoch"]) is not int or stop["epoch"] < 0:
            return "stop"
        if type(stop["pending"]) is not bool:
            return "stop"
 
    # agents: opcional, lista de dicts estritos — REPRO 4, REPRO 7
    if "agents" in s:
        agents = s["agents"]
        if not isinstance(agents, list):
            return "agents"
        if len(agents) > MAX_AGENTS:
            return "agents"
        total_bytes = 0
        for a in agents:
            nb, merr = _measure_json_bytes(a, budget=MAX_AGENT_BYTES - total_bytes)
            if merr:
                return "agents"
            total_bytes += nb
            if total_bytes > MAX_AGENT_BYTES:
                return "agents"
            if not isinstance(a, dict):
                return "agents"
            # Campos permitidos: method_version OMITIDO nesta entrega (dev A 10/11):
            # sem texto livre e sem allowlist fechada de IDs locais ainda —
            # a presenca do campo rejeita o agente pela allowlist
            allowed_agent_fields = {"source", "n_samples", "label", "calibrated"}
            if not _only(a, allowed_agent_fields):
                return "agents"
            source = a.get("source")
            if not isinstance(source, str) or source not in AGENT_SOURCES:
                return "agents"
            n_samples = a.get("n_samples")
            if type(n_samples) is not int or n_samples < 0:
                return "agents"
            label = a.get("label")
            if not isinstance(label, str) or label not in AGENT_LABELS:
                return "agents"
            calibrated = a.get("calibrated")
            if type(calibrated) is not bool:
                return "agents"
            # REPRO 4: calibrated=True SEMPRE rejeitado até contrato medido verificável
            if calibrated is True:
                return "agents"
 
    # results: opcional, dict por currency — REPRO 3, REPRO 7
    if "results" in s:
        results = s["results"]
        if not isinstance(results, dict):
            return "results"
        if len(results) > MAX_RESULTS:
            return "results"
        total_bytes = 0
        for currency, data in results.items():
            nb, merr = _measure_json_bytes({currency: data}, budget=MAX_RESULT_BYTES - total_bytes)
            if merr:
                return "results"
            total_bytes += nb
            if total_bytes > MAX_RESULT_BYTES:
                return "results"
            # REPRO 3: validar tipo antes de regex; usar fullmatch
            if not isinstance(currency, str):
                return "results"
            if not CURRENCY_PATTERN.fullmatch(currency):
                return "results"
            if not isinstance(data, dict) or not _only(data, {"count", "won", "lost", "profit"}):
                return "results"
            for field in ("count", "won", "lost"):
                v = data.get(field)
                if type(v) is not int or v < 0:
                    return "results"
            # REPRO 3: validar wins+losses <= count
            count = data.get("count", 0)
            won = data.get("won", 0)
            lost = data.get("lost", 0)
            if won + lost > count:
                return "results"
            # profit: float finito, pode ser negativo; ausente = INDISPONÍVEL (nunca 0)
            if "profit" in data:
                p = data["profit"]
                if type(p) not in (int, float) or not _finite(p):
                    return "results"
 
    # sources: opcional, dict por fonte — REPRO 2, REPRO 7
    if "sources" in s:
        sources = s["sources"]
        if not isinstance(sources, dict):
            return "sources"
        if len(sources) > MAX_SOURCES:
            return "sources"
        total_bytes = 0
        for src, data in sources.items():
            nb, merr = _measure_json_bytes({src: data}, budget=MAX_SOURCE_BYTES - total_bytes)
            if merr:
                return "sources"
            total_bytes += nb
            if total_bytes > MAX_SOURCE_BYTES:
                return "sources"
            # REPRO 2: chaves em allowlist (enum)
            if not isinstance(src, str) or src not in SOURCE_ALLOWLIST:
                return "sources"
            if not isinstance(data, dict) or not _only(data, {"health", "acq_age_s"}):
                return "sources"
            if not isinstance(data.get("health"), str) or data.get("health") not in SOURCE_HEALTH:
                return "sources"
            acq = data.get("acq_age_s")
            if type(acq) not in (int, float) or not _finite(acq) or acq < 0:
                return "sources"
 
    # demo_entries v4 — REPRO 8, REPRO 7
    if "demo_entries" in s:
        entries = s["demo_entries"]
        if not isinstance(entries, list) or len(entries) > MAX_ENTRIES:
            return "demo_entries"
        for e in entries:
            if not isinstance(e, dict):
                return "demo_entries"
            # Campos permitidos v4 (sem contract_id int, sem account, sem loginid, sem is_virtual)
            allowed = {"ordinal", "symbol", "direction", "stake", "opened_at", "status", "profit", "currency"}
            if not _only(e, allowed):
                return "demo_entries"
            # ordinal opaco obrigatório — REPRO 3: fullmatch + tipo antes
            ordinal = e.get("ordinal")
            if not isinstance(ordinal, str) or not ORDINAL_PATTERN.fullmatch(ordinal):
                return "demo_entries"
            # symbol
            if not _text(e.get("symbol", ""), 16):
                return "demo_entries"
            # direction
            if not isinstance(e.get("direction"), str) or e.get("direction") not in {"CALL", "PUT"}:
                return "demo_entries"
            # stake: numérico finito >= 0 (type exato, não bool)
            stake = e.get("stake")
            if type(stake) not in (int, float) or not _finite(stake) or stake < 0:
                return "demo_entries"
            # opened_at: int >= 0
            opened = e.get("opened_at")
            if type(opened) is not int or opened < 0:
                return "demo_entries"
            # status
            if not isinstance(e.get("status"), str) or e.get("status") not in ENTRY_STATUS:
                return "demo_entries"
            # profit: opcional, numérico finito
            if "profit" in e:
                p = e["profit"]
                if type(p) not in (int, float) or not _finite(p):
                    return "demo_entries"
            # REPRO 8: currency OBRIGATÓRIA quando há stake ou profit
            has_stake = "stake" in e and e["stake"] is not None
            has_profit = "profit" in e and e["profit"] is not None
            if (has_stake or has_profit) and "currency" not in e:
                return "demo_entries"
            # currency: se presente, 3 letras maiúsculas — REPRO 3: fullmatch + tipo antes
            if "currency" in e:
                cur = e["currency"]
                if not isinstance(cur, str) or not CURRENCY_PATTERN.fullmatch(cur):
                    return "demo_entries"
 
    # errors v4: code DEVE estar em ERROR_MESSAGES; message DEVE ser igual a ERROR_MESSAGES[code] — REPRO 6, REPRO 7
    if "errors" in s:
        errs = s["errors"]
        if not isinstance(errs, list) or len(errs) > MAX_ERRORS:
            return "errors"
        for e in errs:
            if not isinstance(e, dict) or not _only(e, {"ts", "code", "message"}):
                return "errors"
            if type(e.get("ts")) is not int or e["ts"] < 0:
                return "errors"
            code = e.get("code")
            if not isinstance(code, str) or not _CODE.fullmatch(code):
                return "errors"
            # REPRO 6: code DEVE estar em ERROR_MESSAGES keys
            if code not in ERROR_MESSAGES:
                return "errors"
            msg = e.get("message")
            # REPRO 6: message DEVE ser exatamente ERROR_MESSAGES[code]
            if not isinstance(msg, str) or msg != ERROR_MESSAGES[code]:
                return "errors"
 
    # REAL PROIBIDO: mode deve ser DEMO (já validado na v1, mas reforçamos)
    if s.get("mode") != "DEMO":
        return "mode"
 
    return None


def validate_snapshot(s, *, v4: bool = False) -> str | None:
    """None se válido, senão motivo curto (sem ecoar o conteúdo).
    
    Args:
        s: snapshot a validar
        v4: se True, aplica validação v4 opt-in (mais estrita). Default False
            mantém comportamento v1 idêntico.
    
    Returns:
        None se válido, string com código de erro curto caso contrário.
    """
    # REPRO 7: Validação de tipo no entry point
    if not isinstance(s, dict):
        return "unknown_field"
    
    # Se v4=True: roda validação v4 PRIMEIRO (inclui verificação de chaves proibidas
    # e validação de tipos/finitude para campos v4). Se passar, roda v1 apenas
    # nos campos comuns (engine_state, mode, stop_all_active, uptime_s, 
    # last_activity_age_s, services, pc, usage) sem find_forbidden e sem
    # validar demo_entries/news/errors (que v4 já validou).
    if v4:
        v4_result = _validate_v4_fields(s)
        if v4_result is not None:
            return v4_result
        # v4 passou: validar campos comuns v1 (sem find_forbidden, sem demo_entries/news/errors)
        return _validate_v1(s, allow_extra_fields=True, skip_v4_fields=True)
    
    # v4=False: validação v1 pura (comportamento original idêntico)
    return _validate_v1(s, allow_extra_fields=False, skip_v4_fields=False)
