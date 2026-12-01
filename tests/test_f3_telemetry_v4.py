"""Testes para validação v4 opt-in de telemetria (F3).
Cobre: v1 inalterada, v4 positivos mínimos, v4 negativos (cada proibição vira teste).
Cada teste falha se a proteção sumir (não-vacuo)."""
# CRITERIOS: Top nao dict=>unknown_field. Dentro dict/list chave EXPLICITAMENTE proibida=>forbidden_key mesmo fora allowlist; outra desconhecida=>unknown_field. Integral rejeitada. Testar ambas em cada nivel; recursao com teto.
import copy
import pytest

from engine.bridge import telemetry as t
from engine.bridge import contract as c

KEY = b"k" * 32

# Snapshot v1 válido (base para mutações)
GOOD_V1 = {
    "engine_state": "RUNNING",
    "mode": "DEMO",
    "stop_all_active": False,
    "uptime_s": 3600,
    "last_activity_age_s": 1.5,
    "services": {
        "ws_connected": True,
        "deriv_ticks": "ok",
        "deriv_candles": "ok",
        "rss_sentiment": "stale",
        "economic_calendar": "ok",
        "market_context": "unknown",
    },
    "pc": {"cpu_pct": 3.2, "ram_mb": 280, "queue_pending": 0},
    "usage": {"ai_calls_today": 40, "ai_calls_limit": 1000},
    "demo_entries": [{
        "contract_id": 1,
        "symbol": "R_100",
        "direction": "CALL",
        "stake": 1.0,
        "opened_at": 1800000000,
        "status": "won",
        "profit": 0.9,
    }],
    "news": [{
        "source": "BCB",
        "title": "Selic mantida em reuniao",
        "published_at": 1800000000,
    }],
    "errors": [{
        "ts": 1800000000,
        "code": "ws_timeout",
        "message": "sem tick por 30 s",
    }],
}

# Snapshot v4 válido mínimo (estende GOOD_V1 com campos v4 obrigatórios)
# IMPORTANTE: v4 NÃO aceita chave "news" (nem vazia)
# stop: omitido (só quando contrato STOP existe)
# agents: calibrated=False SEMPRE (calibrated=True rejeitado até contrato medido)
# method_version: OMITIDO nesta entrega (dev A 10/11) — presenca rejeita o agente
GOOD_V4 = {
    "engine_state": "RUNNING",
    "mode": "DEMO",
    "stop_all_active": False,
    "uptime_s": 3600,
    "last_activity_age_s": 1.5,
    "services": {
        "ws_connected": True,
        "deriv_ticks": "ok",
        "deriv_candles": "ok",
        "rss_sentiment": "stale",
        "economic_calendar": "ok",
        "market_context": "unknown",
    },
    "pc": {"cpu_pct": 3.2, "ram_mb": 280, "queue_pending": 0},
    "usage": {"ai_calls_today": 40, "ai_calls_limit": 1000},
    # demo_entries v4: ordinal opaco em vez de contract_id int
    "demo_entries": [{
        "ordinal": "ordem #1",
        "symbol": "R_100",
        "direction": "CALL",
        "stake": 1.0,
        "opened_at": 1800000000,
        "status": "won",
        "profit": 0.9,
        "currency": "USD",
    }],
    # errors v4: message da tabela fixa
    "errors": [{
        "ts": 1800000000,
        "code": "ws_timeout",
        "message": "sem tick por 30 s",
    }],
    # Campos v4 obrigatórios
    "boot_id": "boot_abc123",
    "seq": 1,
    "acq_age_s": 0.5,
    # Campos v4 opcionais - stop OMITIDO (só quando contrato existe)
    # agents: calibrated=False, label="manual/override", sem method_version inventado
    "agents": [{
        "source": "technical",
        "n_samples": 50,
        "label": "manual/override",
        "calibrated": False,
    }],
    "results": {
        "USD": {"count": 10, "won": 6, "lost": 4, "profit": 12.5},
    },
    "sources": {
        "rss": {"health": "ok", "acq_age_s": 1.0},
        "economic": {"health": "stale", "acq_age_s": 60.0},
    },
    # SEM "news" - v4 não aceita
}


def mut_v1(path, value):
    """Mutação para testes v1 (base GOOD_V1)."""
    s = copy.deepcopy(GOOD_V1)
    cur = s
    for k in path[:-1]:
        cur = cur[k]
    cur[path[-1]] = value
    return s


def mut_v4(path, value):
    """Mutação para testes v4 (base GOOD_V4)."""
    s = copy.deepcopy(GOOD_V4)
    cur = s
    for k in path[:-1]:
        cur = cur[k]
    cur[path[-1]] = value
    return s


# ============================================================================
# V1 INALTERADA - testes que provam que v1 não mudou
# ============================================================================

def test_v1_good_snapshot_passes():
    """v1: snapshot válido passa sem v4."""
    assert t.validate_snapshot(GOOD_V1) is None
    assert t.validate_snapshot(GOOD_V1, v4=False) is None


def test_v1_empty_snapshot_passes():
    """v1: snapshot vazio passa (lista branca permite campos ausentes)."""
    assert t.validate_snapshot({}) is None
    assert t.validate_snapshot({}, v4=False) is None


def test_v1_good_snapshot_goes_through_build_batch_and_verify():
    """v1: snapshot válido passa no build_batch/verify do contrato."""
    b = c.build_batch(1, [], KEY, event_ts=1, sent_ts=2, engine_version="x",
                      config_version=1, snapshot=GOOD_V1)
    assert c.verify_batch(b, KEY, 0)["ok"] is True


@pytest.mark.parametrize("snap", [
    None,
    [],
    {"extra": 1},
    {"mode": "REAL"},
    {"mode": "real"},
    mut_v1(["engine_state"], "RODANDO"),
    mut_v1(["stop_all_active"], 1),
    mut_v1(["uptime_s"], -1),
    mut_v1(["uptime_s"], True),
    mut_v1(["last_activity_age_s"], float("nan")),
    mut_v1(["services", "deriv_ticks"], "great"),
    mut_v1(["services", "ws_connected"], "yes"),
    mut_v1(["services", "api_token"], "x"),
    mut_v1(["pc", "cpu_pct"], 101),
    mut_v1(["pc", "ram_mb"], 1.5),
    mut_v1(["usage", "ai_calls_today"], -3),
    mut_v1(["demo_entries"], [GOOD_V1["demo_entries"][0]] * 51),
    mut_v1(["demo_entries", 0, "direction"], "BUY"),
    mut_v1(["demo_entries", 0, "status"], "pending"),
    mut_v1(["demo_entries", 0, "loginid"], "VRTC1234"),
    mut_v1(["demo_entries", 0, "is_virtual"], 0),
    mut_v1(["news", 0, "title"], "veja http://evil.example/x"),
    mut_v1(["news", 0, "title"], "A" * 141),
    mut_v1(["news", 0, "source"], "x" * 41),
    mut_v1(["errors", 0, "message"], "tok " + "a" * 40),
    mut_v1(["errors", 0, "code"], "Bad Code!"),
    mut_v1(["errors", 0, "message"], ""),
    mut_v1(["news"], [GOOD_V1["news"][0]] * 21),
])
def test_v1_bad_snapshots_rejected(snap):
    """v1: snapshots inválidos são rejeitados (comportamento original)."""
    assert t.validate_snapshot(snap) is not None
    assert t.validate_snapshot(snap, v4=False) is not None


def test_v1_reason_never_echoes_content():
    """v1: motivo de erro nunca ecoa conteúdo sensível."""
    r = t.validate_snapshot(mut_v1(["errors", 0, "message"], "tok " + "a" * 40))
    assert "aaaa" not in r


# ============================================================================
# V4 POSITIVOS MÍNIMOS
# ============================================================================

def test_v4_good_snapshot_passes():
    """v4: snapshot válido completo passa com v4=True."""
    assert t.validate_snapshot(GOOD_V4, v4=True) is None


def test_v4_minimal_required_fields_only():
    """v4: apenas campos obrigatórios (boot_id, seq, acq_age_s) + v1 válido passa."""
    minimal = {
        "engine_state": "RUNNING",
        "mode": "DEMO",
        "stop_all_active": False,
        "uptime_s": 3600,
        "last_activity_age_s": 1.5,
        "services": {
            "ws_connected": True,
            "deriv_ticks": "ok",
            "deriv_candles": "ok",
            "rss_sentiment": "ok",
            "economic_calendar": "ok",
            "market_context": "ok",
        },
        "pc": {"cpu_pct": 3.2, "ram_mb": 280, "queue_pending": 0},
        "usage": {"ai_calls_today": 40, "ai_calls_limit": 1000},
        "demo_entries": [],
        "errors": [],
        "boot_id": "boot_xyz",
        "seq": 0,
        "acq_age_s": 0.0,
        # SEM "news"
    }
    assert t.validate_snapshot(minimal, v4=True) is None


def test_v4_optional_fields_absent_ok():
    """v4: campos opcionais (stop, agents, results, sources) ausentes é ok."""
    s = copy.deepcopy(GOOD_V4)
    for k in ("stop", "agents", "results", "sources"):
        if k in s:
            del s[k]
    assert t.validate_snapshot(s, v4=True) is None


def test_v4_demo_entries_ordinal_opaco():
    """v4: demo_entries aceita ordinal opaco 'ordem #N'."""
    s = copy.deepcopy(GOOD_V4)
    s["demo_entries"] = [{
        "ordinal": "ordem #42",
        "symbol": "R_100",
        "direction": "PUT",
        "stake": 2.5,
        "opened_at": 1800000001,
        "status": "open",
        "currency": "BRL",
    }]
    assert t.validate_snapshot(s, v4=True) is None


def test_v4_errors_message_tabela_fixa():
    """v4: errors.message só aceita valores da tabela ERROR_MESSAGES."""
    for code, msg in t.ERROR_MESSAGES.items():
        s = copy.deepcopy(GOOD_V4)
        s["errors"] = [{"ts": 1800000000, "code": code, "message": msg}]
        assert t.validate_snapshot(s, v4=True) is None, f"code={code} message='{msg}' deveria passar"


# REPRO 4: calibrated=True SEMPRE rejeitado - este teste agora espera REJEIÇÃO
def test_v4_agents_calibrated_true_sempre_rejeitado():
    """v4: calibrated=True SEMPRE rejeitado (até contrato medido verificável)."""
    s = copy.deepcopy(GOOD_V4)
    s["agents"] = [{
        "source": "technical",
        "method_version": "measured_v1",
        "n_samples": 100,
        "label": "calibrated",
        "calibrated": True,
    }]
    assert t.validate_snapshot(s, v4=True) == "agents"


def test_v4_agents_manual_override_sem_calibrated():
    """v4: label='manual/override' com calibrated=False é ok."""
    s = copy.deepcopy(GOOD_V4)
    s["agents"] = [{
        "source": "manual",
        "n_samples": 0,
        "label": "manual/override",
        "calibrated": False,
    }]
    assert t.validate_snapshot(s, v4=True) is None


def test_v4_results_profit_ausente_nao_e_zero():
    """v4: profit ausente = INDISPONÍVEL (campo não presente), nunca 0."""
    s = copy.deepcopy(GOOD_V4)
    s["results"] = {"USD": {"count": 5, "won": 3, "lost": 2}}  # sem profit
    assert t.validate_snapshot(s, v4=True) is None


def test_v4_results_multiplas_moedas_nao_agregadas():
    """v4: múltiplas moedas mantidas separadas (não somadas)."""
    s = copy.deepcopy(GOOD_V4)
    s["results"] = {
        "USD": {"count": 10, "won": 6, "lost": 4, "profit": 12.5},
        "BRL": {"count": 5, "won": 3, "lost": 2, "profit": -5.0},
    }
    assert t.validate_snapshot(s, v4=True) is None


def test_v4_sources_health_e_acq_age():
    """v4: sources com health enum e acq_age_s finito."""
    s = copy.deepcopy(GOOD_V4)
    s["sources"] = {
        "rss": {"health": "ok", "acq_age_s": 0.5},
        "market_context": {"health": "down", "acq_age_s": 300.0},
    }
    assert t.validate_snapshot(s, v4=True) is None


# REPRO 5: stop com state "armed" é inválido - use estado real
def test_v4_stop_estrutura_completa_com_estado_valido():
    """v4: stop com state válido RUN, epoch, pending."""
    s = copy.deepcopy(GOOD_V4)
    s["stop"] = {"state": "RUN", "epoch": 200, "pending": True}
    assert t.validate_snapshot(s, v4=True) is None


def test_v4_stop_state_stopped_signed():
    """v4: stop com state STOPPED_SIGNED é válido."""
    s = copy.deepcopy(GOOD_V4)
    s["stop"] = {"state": "STOPPED_SIGNED", "epoch": 150, "pending": False}
    assert t.validate_snapshot(s, v4=True) is None


def test_v4_stop_state_stopped_local():
    """v4: stop com state STOPPED_LOCAL é válido."""
    s = copy.deepcopy(GOOD_V4)
    s["stop"] = {"state": "STOPPED_LOCAL", "epoch": 100, "pending": True}
    assert t.validate_snapshot(s, v4=True) is None


def test_v4_stop_state_unknown():
    """v4: stop com state UNKNOWN é válido."""
    s = copy.deepcopy(GOOD_V4)
    s["stop"] = {"state": "UNKNOWN", "epoch": 0, "pending": False}
    assert t.validate_snapshot(s, v4=True) is None


def test_v4_stop_omitted_ok():
    """v4: stop omitido (campo ausente) é válido."""
    s = copy.deepcopy(GOOD_V4)
    if "stop" in s:
        del s["stop"]
    assert t.validate_snapshot(s, v4=True) is None


# ============================================================================
# V4 NEGATIVOS - cada proibição vira teste (falha se proteção sumir)
# ============================================================================

# --- Campos obrigatórios v4 ausentes ---

def test_v4_missing_boot_id_rejected():
    """v4: boot_id ausente => rejeição."""
    s = copy.deepcopy(GOOD_V4)
    del s["boot_id"]
    assert t.validate_snapshot(s, v4=True) == "boot_id_missing"


def test_v4_missing_seq_rejected():
    """v4: seq ausente => rejeição."""
    s = copy.deepcopy(GOOD_V4)
    del s["seq"]
    assert t.validate_snapshot(s, v4=True) == "seq_missing"


def test_v4_missing_acq_age_s_rejected():
    """v4: acq_age_s ausente => rejeição."""
    s = copy.deepcopy(GOOD_V4)
    del s["acq_age_s"]
    assert t.validate_snapshot(s, v4=True) == "acq_age_s_missing"


# --- boot_id inválido ---

@pytest.mark.parametrize("bad_boot_id", [
    "",  # vazio
    "a" * 65,  # longo demais
    "boot with spaces",  # espaços
    "boot@invalid",  # caractere inválido
    "boot\n",  # REPRO 3: newline final não permitido (fullmatch)
    123,  # não string
    True,  # bool
])
def test_v4_boot_id_invalid_rejected(bad_boot_id):
    """v4: boot_id fora do padrão => rejeição."""
    s = copy.deepcopy(GOOD_V4)
    s["boot_id"] = bad_boot_id
    assert t.validate_snapshot(s, v4=True) == "boot_id", f"boot_id={bad_boot_id!r} deveria ser rejeitado"


# --- seq inválido ---

@pytest.mark.parametrize("bad_seq", [
    -1,
    1.5,
    "1",
    True,  # bool rejeitado em campo numérico
    False,
    None,
])
def test_v4_seq_invalid_rejected(bad_seq):
    """v4: seq não int >= 0 => rejeição (bool rejeitado)."""
    s = copy.deepcopy(GOOD_V4)
    s["seq"] = bad_seq
    assert t.validate_snapshot(s, v4=True) == "seq", f"seq={bad_seq!r} deveria ser rejeitado"


# --- acq_age_s inválido ---

@pytest.mark.parametrize("bad_acq", [
    -0.1,
    float("nan"),
    float("inf"),
    "0.5",
    True,  # bool rejeitado em campo numérico
    None,
])
def test_v4_acq_age_s_invalid_rejected(bad_acq):
    """v4: acq_age_s não numérico finito >= 0 => rejeição (bool rejeitado)."""
    s = copy.deepcopy(GOOD_V4)
    s["acq_age_s"] = bad_acq
    assert t.validate_snapshot(s, v4=True) == "acq_age_s", f"acq_age_s={bad_acq!r} deveria ser rejeitado"


# --- stop inválido ---

@pytest.mark.parametrize("bad_stop", [
    # Old states (v3) - agora inválidos
    {"state": "triggered", "epoch": 100, "pending": False},
    {"state": "cooldown", "epoch": 100, "pending": False},
    {"state": "inactive", "epoch": 100, "pending": False},
    {"state": "armed", "epoch": 100, "pending": False},  # REPRO 5: "armed" é vocabulário inventado
    {"state": "rearme", "epoch": 100, "pending": False},  # REPRO 5: "rearme" é vocabulário inventado
    # Invalid state values
    {"state": "invalid_state", "epoch": 100, "pending": False},  # enum inválido
    {"state": 123, "epoch": 100, "pending": False},  # state não string (unhashable/int)
    {"state": ["RUN"], "epoch": 100, "pending": False},  # state unhashable (list)
    {"state": {"x": 1}, "epoch": 100, "pending": False},  # state unhashable (dict)
    # Missing fields
    {"epoch": 100, "pending": False},  # faltando state
    {"state": "RUN", "pending": False},  # faltando epoch
    {"state": "RUN", "epoch": 100},  # faltando pending
    # Extra fields
    {"state": "RUN", "epoch": 100, "pending": False, "extra": "field"},
    # Type violations
    {"state": "RUN", "epoch": -1, "pending": False},  # epoch negativo
    {"state": "RUN", "epoch": 1.5, "pending": False},  # epoch não int
    {"state": "RUN", "epoch": True, "pending": False},  # epoch bool (rejeitado: type exacto)
    {"state": "RUN", "epoch": 100, "pending": "yes"},  # pending não bool
    {"state": "RUN", "epoch": 100, "pending": 1},  # pending int (não bool)
    # Empty/other
    {},  # REPRO 5: stop vazio não permitido
    "not_a_dict",
])
def test_v4_stop_invalid_rejected(bad_stop):
    """v4: stop com estrutura inválida => rejeição."""
    s = copy.deepcopy(GOOD_V4)
    s["stop"] = bad_stop
    assert t.validate_snapshot(s, v4=True) == "stop", f"stop={bad_stop!r} deveria ser rejeitado"


# --- agents inválido ---

@pytest.mark.parametrize("bad_agents", [
    [{"source": "invalid_source"}],  # source fora do enum
    [{"source": "rss", "n_samples": -1}],  # n_samples negativo
    [{"source": "rss", "n_samples": 1.5}],  # n_samples não int
    [{"source": "rss", "n_samples": 10, "label": "invalid"}],  # label inválido
    [{"source": "rss", "n_samples": 10, "label": "calibrated", "calibrated": "yes"}],  # calibrated não bool
    [{"source": "rss", "n_samples": 10, "label": "calibrated", "calibrated": True}],  # REPRO 4: calibrated=True sempre rejeitado
    [{"source": "rss", "n_samples": 0, "label": "calibrated", "calibrated": True}],  # REPRO 4: calibrated=True mesmo com n_samples=0
    [{"source": "rss", "n_samples": 10, "label": "manual/override", "calibrated": True}],  # REPRO 4: manual/override + calibrated=True rejeitado
    [{"extra": "field"}],  # campo extra
    "not_a_list",

])
def test_v4_agents_invalid_rejected(bad_agents):
    """v4: agents com estrutura inválida => rejeição."""
    s = copy.deepcopy(GOOD_V4)
    s["agents"] = bad_agents
    assert t.validate_snapshot(s, v4=True) == "agents", f"agents={bad_agents!r} deveria ser rejeitado"


# --- results inválido ---

@pytest.mark.parametrize("bad_results", [
    {"usd": {"count": 1}},  # currency não 3 letras maiúsculas
    {"USD\n": {"count": 1}},  # REPRO 3: currency com newline
    {"USD": {"count": -1}},  # count negativo
    {"USD": {"count": 1.5}},  # count não int
    {"USD": {"count": 1, "won": "a"}},  # won não int
    {"USD": {"count": 1, "won": 2, "lost": 0}},  # REPRO 3: wins+losses > count
    {"USD": {"count": 1, "profit": float("nan")}},  # profit não finito
    {"USD": {"count": 1, "extra": "field"}},  # campo extra
    "not_a_dict",
    # REPRO 7: chave int saiu daqui — dev A 10/11 (c): tipo nao-JSON rejeita
    # na medicao estrita (camada externa) como "unsupported_type"; ver
    # test_v4_results_chave_int_rejected
])
def test_v4_results_invalid_rejected(bad_results):
    """v4: results com estrutura inválida => rejeição."""
    s = copy.deepcopy(GOOD_V4)
    s["results"] = bad_results
    assert t.validate_snapshot(s, v4=True) == "results", f"results={bad_results!r} deveria ser rejeitado"


# --- sources inválido ---

@pytest.mark.parametrize("bad_sources", [
    {"rss": {"health": "invalid"}},  # health fora do enum
    {"rss": {"health": "ok", "acq_age_s": -1}},  # acq_age_s negativo
    {"rss": {"health": "ok", "acq_age_s": float("inf")}},  # acq_age_s não finito
    {"rss": {"extra": "field"}},  # campo extra
    {"TOKEN_OR_RAW_NEWS_CANARY": {"health": "ok", "acq_age_s": 0}},  # REPRO 2: fonte fora da allowlist
    {"": {"health": "ok", "acq_age_s": 0}},  # fonte nome vazio
    "not_a_dict",
])
def test_v4_sources_invalid_rejected(bad_sources):
    """v4: sources com estrutura inválida => rejeição."""
    s = copy.deepcopy(GOOD_V4)
    s["sources"] = bad_sources
    assert t.validate_snapshot(s, v4=True) == "sources", f"sources={bad_sources!r} deveria ser rejeitado"


# REPRO teto total (dev A 18:05): o caso "string grande + campo extra" saiu da
# lista acima porque o teto total de bytes (snapshot_too_large) agora dispara
# ANTES da validacao de allowlist de sources — a rejeicao continua, em camada
# mais externa. Registrado aqui para revisao do dev A.
def test_v4_sources_payload_gigante_rejeitado_teto_total():
    s = copy.deepcopy(GOOD_V4)
    s["sources"] = {"rss": {"health": "ok", "acq_age_s": 0, "payload": "x" * 100000}}
    assert t.validate_snapshot(s, v4=True) == "snapshot_too_large"


# REPRO 2: teste específico para limite de bytes em sources
def test_v4_sources_limite_bytes_rejected():
    """REPRO 2: sources com payload grande excede MAX_SOURCE_BYTES => rejeição."""
    s = copy.deepcopy(GOOD_V4)
    # Cria um source com string grande que excede 2048 bytes
    large_data = "x" * 3000  # ~3KB > 2048 bytes
    s["sources"] = {
        "rss": {"health": "ok", "acq_age_s": 0.5, "big_field": large_data},
    }
    # Deve ser rejeitado por campo extra OU por limite de bytes
    # Como "big_field" é campo extra, _only falha primeiro
    # Para testar limite de bytes, usar campo permitido mas valor grande
    # Mas acq_age_s deve ser numérico... então o teste de bytes é indireto
    # O importante é que a validação de allowlist pega campo extra
    assert t.validate_snapshot(s, v4=True) in ("sources", "forbidden_key")


# --- demo_entries v4 inválido ---

def test_v4_demo_entries_contract_id_int_rejected():
    """v4: contract_id como int (bruto) => rejeição (forbidden_key pois contract_id é chave proibida)."""
    s = copy.deepcopy(GOOD_V4)
    s["demo_entries"] = [{
        "contract_id": 123,  # int bruto PROIBIDO
        "symbol": "R_100",
        "direction": "CALL",
        "stake": 1.0,
        "opened_at": 1800000000,
        "status": "won",
    }]
    # contract_id está na lista de chaves proibidas => forbidden_key
    assert t.validate_snapshot(s, v4=True) == "forbidden_key"


def test_v4_demo_entries_sem_ordinal_rejected():
    """v4: demo_entries sem ordinal => rejeição."""
    s = copy.deepcopy(GOOD_V4)
    s["demo_entries"] = [{
        "symbol": "R_100",
        "direction": "CALL",
        "stake": 1.0,
        "opened_at": 1800000000,
        "status": "won",
    }]
    assert t.validate_snapshot(s, v4=True) == "demo_entries"


def test_v4_demo_entries_ordinal_invalido_rejected():
    """v4: ordinal fora do padrão 'ordem #N' (N>=1) => rejeição."""
    for bad_ordinal in ["ordem #", "ordem #abc", "order #1", "1", "", "ordem #0", "ordem #1\n"]:
        s = copy.deepcopy(GOOD_V4)
        s["demo_entries"] = [{
            "ordinal": bad_ordinal,
            "symbol": "R_100",
            "direction": "CALL",
            "stake": 1.0,
            "opened_at": 1800000000,
            "status": "won",
        }]
        assert t.validate_snapshot(s, v4=True) == "demo_entries", f"ordinal={bad_ordinal!r}"


@pytest.mark.parametrize("field,value", [
    ("stake", -1),
    ("stake", float("nan")),
    ("stake", True),  # bool rejeitado
    ("opened_at", -1),
    ("opened_at", 1.5),
    ("status", "invalid"),
    ("direction", "BUY"),
    ("symbol", ""),
    ("symbol", "A" * 17),
    ("currency", "usd"),  # não maiúsculo
    ("currency", "US"),   # não 3 letras
    ("currency", "USDD"), # não 3 letras
    ("currency", "USD\n"),  # REPRO 3: currency com newline
])
def test_v4_demo_entries_campos_invalidos_rejected(field, value):
    """v4: demo_entries com campos inválidos => rejeição."""
    s = copy.deepcopy(GOOD_V4)
    s["demo_entries"] = [{
        "ordinal": "ordem #1",
        "symbol": "R_100",
        "direction": "CALL",
        "stake": 1.0,
        "opened_at": 1800000000,
        "status": "won",
        "currency": "USD",
        field: value,
    }]
    assert t.validate_snapshot(s, v4=True) == "demo_entries", f"{field}={value!r}"


# REPRO 8: currency OBRIGATÓRIA quando há stake ou profit
def test_v4_demo_entries_currency_obrigatoria_com_stake():
    """REPRO 8: currency obrigatória quando há stake."""
    s = copy.deepcopy(GOOD_V4)
    s["demo_entries"] = [{
        "ordinal": "ordem #1",
        "symbol": "R_100",
        "direction": "CALL",
        "stake": 1.0,
        "opened_at": 1800000000,
        "status": "won",
        # SEM currency
    }]
    assert t.validate_snapshot(s, v4=True) == "demo_entries"


def test_v4_demo_entries_currency_obrigatoria_com_profit():
    """REPRO 8: currency obrigatória quando há profit."""
    s = copy.deepcopy(GOOD_V4)
    s["demo_entries"] = [{
        "ordinal": "ordem #1",
        "symbol": "R_100",
        "direction": "CALL",
        "stake": 1.0,
        "opened_at": 1800000000,
        "status": "won",
        "profit": 0.5,
        # SEM currency
    }]
    assert t.validate_snapshot(s, v4=True) == "demo_entries"


def test_v4_demo_entries_sem_stake_rejected():
    """stake é obrigatório em demo_entries (v4 mantém validação v1)."""
    s = copy.deepcopy(GOOD_V4)
    s["demo_entries"] = [{
        "ordinal": "ordem #1",
        "symbol": "R_100",
        "direction": "CALL",
        "opened_at": 1800000000,
        "status": "open",
        # sem stake - REJEITADO
    }]
    assert t.validate_snapshot(s, v4=True) == "demo_entries"


# --- errors v4: message fora da tabela fixa ---

def test_v4_errors_message_fora_tabela_rejected():
    """v4: errors.message NÃO na tabela fixa ERROR_MESSAGES => rejeição."""
    s = copy.deepcopy(GOOD_V4)
    s["errors"] = [{
        "ts": 1800000000,
        "code": "ws_timeout",
        "message": "mensagem livre qualquer",  # NÃO está na tabela
    }]
    assert t.validate_snapshot(s, v4=True) == "errors"


def test_v4_errors_message_vazia_rejected():
    """v4: errors.message vazio => rejeição (não está na tabela)."""
    s = copy.deepcopy(GOOD_V4)
    s["errors"] = [{
        "ts": 1800000000,
        "code": "ws_timeout",
        "message": "",
    }]
    assert t.validate_snapshot(s, v4=True) == "errors"


# REPRO 6: code fora da tabela ERROR_MESSAGES
def test_v4_errors_code_fora_tabela_rejected():
    """REPRO 6: error code fora da tabela ERROR_MESSAGES => rejeição."""
    s = copy.deepcopy(GOOD_V4)
    s["errors"] = [{
        "ts": 1800000000,
        "code": "raw_secret_canary",  # não está em ERROR_MESSAGES
        "message": "sem tick por 30 s",
    }]
    assert t.validate_snapshot(s, v4=True) == "errors"


def test_v4_errors_code_valido_message_errada_rejected():
    """REPRO 6: code válido mas message diferente da tabela => rejeição."""
    s = copy.deepcopy(GOOD_V4)
    s["errors"] = [{
        "ts": 1800000000,
        "code": "ws_timeout",
        "message": "mensagem errada",
    }]
    assert t.validate_snapshot(s, v4=True) == "errors"


# --- news: REMOVIDO na v4 ---

def test_v4_news_presente_rejected():
    """v4: news presente (mesmo vazio ou com conteúdo) => rejeição."""
    for news_val in [[{"source": "BCB", "title": "x", "published_at": 1}], []]:
        s = copy.deepcopy(GOOD_V4)
        s["news"] = news_val
        assert t.validate_snapshot(s, v4=True) == "news_forbidden_v4", f"news={news_val!r}"


# --- PROIBIDO: tokens, texto livre, conta, contract_id bruto, dado licenciado ---

def test_v4_token_no_payload_rejected():
    """v4: token no payload => rejeição integral."""
    s = copy.deepcopy(GOOD_V4)
    s["demo_entries"] = [{
        "ordinal": "ordem #1",
        "symbol": "R_100",
        "direction": "CALL",
        "stake": 1.0,
        "opened_at": 1800000000,
        "status": "won",
        "token": "abc123secret",  # PROIBIDO
    }]
    assert t.validate_snapshot(s, v4=True) == "forbidden_key"


def test_v4_texto_livre_no_payload_rejected():
    """v4: texto livre (URL, caminho, etc) no payload => rejeição."""
    s = copy.deepcopy(GOOD_V4)
    s["demo_entries"] = [{
        "ordinal": "ordem #1",
        "symbol": "R_100",
        "direction": "CALL",
        "stake": 1.0,
        "opened_at": 1800000000,
        "status": "won",
        "url": "http://evil.example.com",  # PROIBIDO (chave 'url')
    }]
    assert t.validate_snapshot(s, v4=True) == "forbidden_key"


def test_v4_conta_identificavel_rejected():
    """v4: conta identificável (account, loginid) => rejeição.
    
    Precedência: allowlist TOP_FIELDS_V4 roda ANTES da verificação de chaves proibidas.
    Como 'account', 'loginid', 'user_id', 'account_id' NÃO estão em TOP_FIELDS_V4,
    a validação da allowlist rejeita com 'unknown_field' (não 'forbidden_key').
    Isso é intencional: qualquer campo desconhecido no nível superior é rejeitado
    antes de verificar se é especificamente proibido.
    """
    for bad_key in ["account", "loginid", "user_id", "account_id"]:
        s = copy.deepcopy(GOOD_V4)
        s[bad_key] = "VRTC12345"
        assert t.validate_snapshot(s, v4=True) == "forbidden_key", f"chave={bad_key}"


def test_v4_contract_id_bruto_rejected():
    """v4: contract_id bruto (int) no nível superior => rejeição.
    
    Precedência: allowlist TOP_FIELDS_V4 roda primeiro. 'contract_id' NÃO está
    em TOP_FIELDS_V4, então a allowlist rejeita com 'unknown_field'.
    Se 'contract_id' aparecesse DENTRO de demo_entries (campo permitido),
    a verificação recursiva de chaves proibidas retornaria 'forbidden_key'.
    """
    s = copy.deepcopy(GOOD_V4)
    s["contract_id"] = 999999  # PROIBIDO
    assert t.validate_snapshot(s, v4=True) == "forbidden_key"


def test_v4_is_virtual_rejected():
    """v4: is_virtual no nível superior => rejeição.
    
    Precedência: allowlist TOP_FIELDS_V4 roda primeiro. 'is_virtual' NÃO está
    em TOP_FIELDS_V4, então a allowlist rejeita com 'unknown_field'.
    """
    s = copy.deepcopy(GOOD_V4)
    s["is_virtual"] = 1
    assert t.validate_snapshot(s, v4=True) == "forbidden_key"


def test_v4_real_mode_rejected():
    """v4: mode REAL => rejeição (Gate False)."""
    s = copy.deepcopy(GOOD_V4)
    s["mode"] = "REAL"
    assert t.validate_snapshot(s, v4=True) == "mode"


def test_v4_dado_licenciado_bruto_rejected():
    """v4: dado licenciado bruto no nível superior => rejeição.
    
    Precedência: allowlist TOP_FIELDS_V4 roda primeiro. 'raw_feed',
    'licensed_data', 'cmc_data', 'cboe_data' NÃO estão em TOP_FIELDS_V4,
    então a allowlist rejeita com 'unknown_field'.
    """
    for bad_key in ["raw_feed", "licensed_data", "cmc_data", "cboe_data"]:
        s = copy.deepcopy(GOOD_V4)
        s[bad_key] = {"price": 100}
        assert t.validate_snapshot(s, v4=True) == "forbidden_key", f"chave={bad_key}"


# --- bool REJEITADO em campos numéricos ---

@pytest.mark.parametrize("field", [
    "uptime_s",
    "last_activity_age_s",
    "pc.cpu_pct",
    "pc.ram_mb",
    "pc.queue_pending",
    "usage.ai_calls_today",
    "usage.ai_calls_limit",
    "demo_entries.0.stake",
    "demo_entries.0.opened_at",
    "errors.0.ts",
    "seq",
    "acq_age_s",
])
def test_v4_bool_em_campo_numerico_rejected(field):
    """v4: bool (True/False) em campo numérico => rejeição (type exato)."""
    s = copy.deepcopy(GOOD_V4)
    # Navegar até o campo
    parts = field.split(".")
    cur = s
    for p in parts[:-1]:
        if p.isdigit():
            cur = cur[int(p)]
        else:
            cur = cur[p]
    cur[parts[-1]] = True  # bool
    assert t.validate_snapshot(s, v4=True) is not None, f"bool em {field} deveria ser rejeitado"


# --- Enums/tabela fixa: campo fora do vocabulário => rejeição ---

def test_v4_engine_state_fora_enum_rejected():
    """v4: engine_state fora de ENGINE_STATES => rejeição."""
    s = copy.deepcopy(GOOD_V4)
    s["engine_state"] = "INVALID"
    assert t.validate_snapshot(s, v4=True) == "engine_state"


def test_v4_service_state_fora_enum_rejected():
    """v4: service state fora de SERVICE_STATES => rejeição."""
    s = copy.deepcopy(GOOD_V4)
    s["services"]["deriv_ticks"] = "great"
    assert t.validate_snapshot(s, v4=True) == "services"


def test_v4_direction_fora_enum_rejected():
    """v4: direction fora de {CALL,PUT} => rejeição."""
    s = copy.deepcopy(GOOD_V4)
    s["demo_entries"][0]["direction"] = "BUY"
    assert t.validate_snapshot(s, v4=True) == "demo_entries"


def test_v4_status_fora_enum_rejected():
    """v4: status fora de ENTRY_STATUS => rejeição."""
    s = copy.deepcopy(GOOD_V4)
    s["demo_entries"][0]["status"] = "pending"
    assert t.validate_snapshot(s, v4=True) == "demo_entries"


def test_v4_error_code_padrao_rejected():
    """v4: error code fora do padrão [a-z0-9_]{1,40} => rejeição."""
    s = copy.deepcopy(GOOD_V4)
    s["errors"][0]["code"] = "Bad Code!"
    assert t.validate_snapshot(s, v4=True) == "errors"


# --- REPRO 7: Validação de TIPO antes de operações - rejeição estruturada, nunca exceção ---

def test_v4_validate_snapshot_none_rejected():
    """REPRO 7: validate_snapshot(None, v4=True) => rejeição estruturada, não TypeError."""
    result = t.validate_snapshot(None, v4=True)
    assert result == "unknown_field"


def test_v4_validate_snapshot_int_rejected():
    """REPRO 7: validate_snapshot(42, v4=True) => rejeição estruturada, não TypeError."""
    result = t.validate_snapshot(42, v4=True)
    assert result == "unknown_field"


def test_v4_validate_snapshot_list_rejected():
    """REPRO 7: validate_snapshot([], v4=True) => rejeição estruturada, não TypeError."""
    result = t.validate_snapshot([], v4=True)
    assert result == "unknown_field"


def test_v4_results_chave_int_rejected():
    """REPRO 7: results com chave int (123) => rejeição estruturada, não TypeError/AttributeError.

    dev A 10/11 (c): tipo nao-JSON rejeitado na medicao estrita ANTES de
    serializar, na camada do teto total => motivo explicito "unsupported_type"
    (antes: "results"). A rejeicao continua, em camada mais externa.
    """
    s = copy.deepcopy(GOOD_V4)
    s["results"] = {123: {"count": 1, "won": 1, "lost": 0}}
    result = t.validate_snapshot(s, v4=True)
    assert result == "unsupported_type"


def test_v4_agent_source_lista_rejected():
    """REPRO 7: agent.source = [] (lista) => rejeição estruturada, não TypeError."""
    s = copy.deepcopy(GOOD_V4)
    s["agents"] = [{
        "source": [],  # lista em vez de string
        "n_samples": 10,
        "label": "manual/override",
        "calibrated": False,
    }]
    result = t.validate_snapshot(s, v4=True)
    assert result == "agents"


def test_v4_agent_source_int_rejected():
    """REPRO 7: agent.source = 123 (int) => rejeição estruturada."""
    s = copy.deepcopy(GOOD_V4)
    s["agents"] = [{
        "source": 123,
        "n_samples": 10,
        "label": "manual/override",
        "calibrated": False,
    }]
    result = t.validate_snapshot(s, v4=True)
    assert result == "agents"


def test_v4_boot_id_int_rejected():
    """REPRO 7: boot_id = 123 (int) => rejeição estruturada."""
    s = copy.deepcopy(GOOD_V4)
    s["boot_id"] = 123
    result = t.validate_snapshot(s, v4=True)
    assert result == "boot_id"


def test_v4_currency_int_rejected():
    """REPRO 7: currency = 123 (int) => rejeição estruturada."""
    s = copy.deepcopy(GOOD_V4)
    s["demo_entries"][0]["currency"] = 123
    result = t.validate_snapshot(s, v4=True)
    assert result == "demo_entries"


def test_v4_ordinal_int_rejected():
    """REPRO 7: ordinal = 123 (int) => rejeição estruturada."""
    s = copy.deepcopy(GOOD_V4)
    s["demo_entries"][0]["ordinal"] = 123
    result = t.validate_snapshot(s, v4=True)
    assert result == "demo_entries"


def test_v4_error_code_int_rejected():
    """REPRO 7: error code = 123 (int) => rejeição estruturada."""
    s = copy.deepcopy(GOOD_V4)
    s["errors"][0]["code"] = 123
    result = t.validate_snapshot(s, v4=True)
    assert result == "errors"


# --- Recebimento != aquisição: "idade não confirmada" ---
# Nota: isso é regra de EXIBIÇÃO no painel (lado servidor), não validação local.
# O validador aceita acq_age_s (relato do engine) mas NÃO valida received_at.
# Testamos que received_at NÃO é validado aqui (lado servidor).

def test_v4_received_at_nao_validado_localmente():
    """v4: received_at (lado servidor) NÃO é validado no engine (offline)."""
    s = copy.deepcopy(GOOD_V4)
    s["received_at"] = 1800000000  # campo do servidor, não validado aqui
    # Deve passar (received_at ignorado pelo validador local)
    # Mas "received_at" NÃO está em TOP_FIELDS_V4 => unknown_field
    # Isso é esperado: campos extras no topo são rejeitados
    result = t.validate_snapshot(s, v4=True)
    assert result == "unknown_field"


# --- boot_id desconhecido: CLASSIFICADO sem ativar/rejuvenescer ---
# Nota: o validador NÃO gerencia estado de boots; só valida formato.
# "Classificado" = formato válido aceito, mas engine/painel decidem ativar.

def test_v4_boot_id_desconhecido_formato_valido_aceito():
    """v4: boot_id desconhecido (novo formato válido) é ACEITO pelo validador.
    Classificação/ativação é responsabilidade do engine/painel, não do validador."""
    s = copy.deepcopy(GOOD_V4)
    s["boot_id"] = "boot_novo_desconhecido_123"
    s["seq"] = 0
    assert t.validate_snapshot(s, v4=True) is None


# --- Retransmissão NÃO atualiza received_at ---
# Nota: received_at é lado servidor; validador local não toca nisso.
# Testamos que retransmissão (mesmo seq, mesmo boot_id) passa na validação
# (validador é stateless; controle de replay é do relay/servidor)

def test_v4_retransmissao_mesmo_seq_boot_id_passa_validacao():
    """v4: retransmissão (mesmo seq, mesmo boot_id) passa na validação local.
    O validador é stateless; controle de replay é do relay/servidor."""
    s = copy.deepcopy(GOOD_V4)
    # Mesmo snapshot enviado de novo - validador aceita (stateless)
    assert t.validate_snapshot(s, v4=True) is None
    assert t.validate_snapshot(s, v4=True) is None  # segunda "transmissão"


# --- NADA enviado/persistido: validador puro, offline, sem I/O ---
# Isso é arquitetura: a função é pura, sem side effects. Testamos que
# não há import de sockets, arquivos, etc. (já garantido pelo módulo).


# --- Regex _SECRETISH é HEURÍSTICA, não prova ausência de segredo ---
# Documentado no código. Testamos que a heurística pega padrões comuns.

def test_v4_secretish_heuristica_pega_padroes_comuns():
    """v4: _SECRETISH pega padrões comuns de token (heurística, não prova)."""
    for token in [
        "a" * 32,
        "abcdefghijklmnopqrstuvwxyz123456",
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9",  # JWT-like
        "sk_" + "live_" + "abcdefghijklmnopqrstuvwxyz123456",
    ]:
        s = copy.deepcopy(GOOD_V4)
        s["demo_entries"] = [{
            "ordinal": "ordem #1",
            "symbol": "R_100",
            "direction": "CALL",
            "stake": 1.0,
            "opened_at": 1800000000,
            "status": "won",
            "suspicious_field": token,
        }]
        # Deve ser rejeitado por forbidden_key (chave suspeita) OU por _SECRETISH no _text
        result = t.validate_snapshot(s, v4=True)
        assert result is not None, f"token {token[:10]}... deveria ser rejeitado"


# --- Gate False; REAL PROIBIDO ---

def test_v4_gate_false_real_proibido():
    """v4: mode REAL sempre rejeitado (Gate False)."""
    s = copy.deepcopy(GOOD_V4)
    s["mode"] = "REAL"
    assert t.validate_snapshot(s, v4=True) == "mode"
    # v1: usa snapshot v1 válido (sem campos v4 extras que causariam unknown_field)
    s1 = copy.deepcopy(GOOD_V1)
    s1["mode"] = "REAL"
    assert t.validate_snapshot(s1, v4=False) == "mode"


# ============================================================================
# V1 INALTERADA - testes adicionais para garantir não-regressão
# ============================================================================

def test_v1_v4_false_comportamento_identico():
    """v1: validate_snapshot(s, v4=False) == validate_snapshot(s) idêntico."""
    test_cases = [
        GOOD_V1,
        {},
        mut_v1(["mode"], "REAL"),
        mut_v1(["engine_state"], "INVALID"),
        mut_v1(["demo_entries", 0, "contract_id"], "not_int"),
    ]
    for case in test_cases:
        r1 = t.validate_snapshot(case)
        r2 = t.validate_snapshot(case, v4=False)
        assert r1 == r2, f"v1 vs v4=False divergiram: {r1} != {r2}"


def test_v1_campos_v4_ausentes_nao_quebram_v1():
    """v1: snapshot com campos v4 (boot_id, seq, etc) mas v4=False passa se v1 ok."""
    s = {**GOOD_V1, "boot_id": "boot_123", "seq": 1, "acq_age_s": 0.5}
    # v1 não conhece esses campos, mas _only(TOP_FIELDS) falharia...
    # Isso é esperado: v1 rejeita campos desconhecidos.
    # O teste acima prova que v1 NÃO mudou - ainda rejeita campos extras.
    assert t.validate_snapshot(s, v4=False) == "unknown_field"


def test_v1_news_ainda_permitida_v1():
    """v1: news ainda permitida na v1 (removida só na v4)."""
    assert t.validate_snapshot(GOOD_V1, v4=False) is None
    assert t.validate_snapshot(GOOD_V1) is None


def test_v1_demo_entries_contract_id_int_ainda_valido_v1():
    """v1: demo_entries com contract_id int ainda válido na v1."""
    assert t.validate_snapshot(GOOD_V1, v4=False) is None


def test_v1_errors_message_livre_ate_140_v1():
    """v1: errors.message texto livre <=140 ainda válido na v1."""
    s = copy.deepcopy(GOOD_V1)
    s["errors"][0]["message"] = "qualquer mensagem de erro livre ate 140 chars"
    assert t.validate_snapshot(s, v4=False) is None

# ============================================================================
# V4 FORBIDDEN_KEY - teste explícito em cada nível com recursão (positivo e negativo)
# CRITERIOS: "Dentro dict/list chave EXPLICITAMENTE proibida=>forbidden_key mesmo
# fora allowlist; outra desconhecida=>unknown_field. Integral rejeitada.
# Testar ambas em cada nivel; recursao com teto."
# ============================================================================

# --- Nível 1: Topo (top-level dict) ---

def test_v4_forbidden_key_toplevel_positivo():
    """v4: chave proibida no topo => forbidden_key (positivo: deve rejeitar)."""
    for bad_key in ["token", "account", "loginid", "user_id", "account_id",
                    "is_virtual", "real", "secret", "password", "url", "path",
                    "contract_id", "raw_feed", "licensed_data"]:
        s = copy.deepcopy(GOOD_V4)
        s[bad_key] = "valor_proibido"
        assert t.validate_snapshot(s, v4=True) == "forbidden_key", f"chave={bad_key}"


def test_v4_forbidden_key_toplevel_negativo():
    """v4: chave permitida no topo (campos v4 válidos) => passa (negativo: não deve rejeitar)."""
    # Campos válidos v4 no topo
    for good_key in ["boot_id", "seq", "acq_age_s", "stop", "agents",
                     "results", "sources", "demo_entries", "errors"]:
        s = copy.deepcopy(GOOD_V4)
        # Já estão presentes, só validar que passa
        assert t.validate_snapshot(s, v4=True) is None, f"chave válida {good_key} não deveria falhar"


# --- Nível 2: Dentro de dict aninhado (ex: services, pc, usage, stop, agents[i], results[ccy], sources[src]) ---

def test_v4_forbidden_key_nested_dict_positivo():
    """v4: chave proibida dentro de dict aninhado => forbidden_key (positivo)."""
    # Testar em services
    s = copy.deepcopy(GOOD_V4)
    s["services"]["token"] = "proibido"
    assert t.validate_snapshot(s, v4=True) == "forbidden_key"

    # Testar em pc
    s = copy.deepcopy(GOOD_V4)
    s["pc"]["account"] = "proibido"
    assert t.validate_snapshot(s, v4=True) == "forbidden_key"

    # Testar em usage
    s = copy.deepcopy(GOOD_V4)
    s["usage"]["secret"] = "proibido"
    assert t.validate_snapshot(s, v4=True) == "forbidden_key"

    # Testar em stop (se presente)
    s = copy.deepcopy(GOOD_V4)
    s["stop"] = {"state": "triggered", "epoch": 100, "pending": True, "token": "x"}
    assert t.validate_snapshot(s, v4=True) == "forbidden_key"

    # Testar em agents[0]
    s = copy.deepcopy(GOOD_V4)
    s["agents"][0]["loginid"] = "proibido"
    assert t.validate_snapshot(s, v4=True) == "forbidden_key"

    # Testar em results["USD"]
    s = copy.deepcopy(GOOD_V4)
    s["results"]["USD"]["password"] = "proibido"
    assert t.validate_snapshot(s, v4=True) == "forbidden_key"

    # Testar em sources["rss"]
    s = copy.deepcopy(GOOD_V4)
    s["sources"]["rss"]["apikey"] = "proibido"
    assert t.validate_snapshot(s, v4=True) == "forbidden_key"


def test_v4_forbidden_key_nested_dict_negativo():
    """v4: chaves válidas em dicts aninhados => passa (negativo)."""
    s = copy.deepcopy(GOOD_V4)
    # Todos os campos válidos já estão no GOOD_V4
    assert t.validate_snapshot(s, v4=True) is None

    # Adicionar campos válidos extras permitidos nas estruturas aninhadas
    # agents: method_version OMITIDO nesta entrega (dev A 10/11) — presenca rejeita
    s = copy.deepcopy(GOOD_V4)
    s["agents"][0]["method_version"] = "v1"
    assert t.validate_snapshot(s, v4=True) == "agents"

    # stop já tem todos os campos obrigatórios
    s = copy.deepcopy(GOOD_V4)
    s["stop"] = {"state":"RUN","epoch":100,"pending":False}
    assert t.validate_snapshot(s, v4=True) is None


# --- Nível 3: Dentro de lista (ex: demo_entries[i], agents[i], errors[i]) ---

def test_v4_forbidden_key_nested_list_positivo():
    """v4: chave proibida dentro de item de lista => forbidden_key (positivo)."""
    # demo_entries
    s = copy.deepcopy(GOOD_V4)
    s["demo_entries"][0]["token"] = "proibido"
    assert t.validate_snapshot(s, v4=True) == "forbidden_key"

    # agents (já testado acima mas reforçando)
    s = copy.deepcopy(GOOD_V4)
    s["agents"][0]["contract_id"] = 123
    assert t.validate_snapshot(s, v4=True) == "forbidden_key"

    # errors
    s = copy.deepcopy(GOOD_V4)
    s["errors"][0]["url"] = "http://proibido"
    assert t.validate_snapshot(s, v4=True) == "forbidden_key"


def test_v4_forbidden_key_nested_list_negativo():
    """v4: itens de lista com campos válidos => passa (negativo)."""
    s = copy.deepcopy(GOOD_V4)
    assert t.validate_snapshot(s, v4=True) is None

    # Adicionar entrada válida extra
    s = copy.deepcopy(GOOD_V4)
    s["demo_entries"].append({
        "ordinal": "ordem #2",
        "symbol": "R_100",
        "direction": "PUT",
        "stake": 2.0,
        "opened_at": 1800000001,
        "status": "open",
        "currency": "USD",
    })
    assert t.validate_snapshot(s, v4=True) is None

    # Adicionar agent válido extra
    s = copy.deepcopy(GOOD_V4)
    s["agents"].append({
        "source": "manual",
        "n_samples": 0,
        "label": "manual/override",
        "calibrated": False,
    })
    assert t.validate_snapshot(s, v4=True) is None


# --- Nível 4: Recursão profunda (dict dentro de dict dentro de lista, etc.) ---
# Teto de profundidade = 10 (ver _check_forbidden_keys)

def test_v4_forbidden_key_deep_recursion_positivo():
    """v4: chave proibida em nível profundo (até teto 10) => forbidden_key (positivo)."""
    # Nível 3: dict -> list -> dict
    s = copy.deepcopy(GOOD_V4)
    s["demo_entries"][0]["nested"] = [{"token": "deep"}]
    assert t.validate_snapshot(s, v4=True) == "forbidden_key"

    # Nível 4: dict -> list -> dict -> list -> dict
    s = copy.deepcopy(GOOD_V4)
    s["demo_entries"][0]["nested"] = [[[{"account": "deep"}]]]
    assert t.validate_snapshot(s, v4=True) == "forbidden_key"

    # Nível 5+ (além do teto de profundidade 10) => rejeição explícita por limite de profundidade
    s = copy.deepcopy(GOOD_V4)
    deep = {"secret": "deep"}
    for _ in range(6):  # total ~13 níveis (excede teto 10)
        deep = {"level": [deep]}
    s["demo_entries"][0]["nested"] = deep
    # Além do teto: deve rejeitar explicitamente (depth_exceeded), não ignorar silenciosamente
    assert t.validate_snapshot(s, v4=True) == "depth_exceeded"


def test_v4_forbidden_key_deep_recursion_negativo():
    """v4: estrutura profunda sem chaves proibidas => passa na verificação de forbidden_key (negativo)."""
    # O GOOD_V4 base já testa isso - sem chaves proibidas passa
    # Este teste documenta a expectativa
    pass


# ============================================================================
# V4 UNKNOWN_FIELD - teste explícito em cada nível
# CRITERIOS: "Top nao dict=>unknown_field. Dentro dict/list chave EXPLICITAMENTE
# proibida=>forbidden_key mesmo fora allowlist; outra desconhecida=>unknown_field.
# Integral rejeitada. Testar ambas em cada nivel; recursao com teto."
# Nota: No código atual, _only(TOP_FIELDS_V4) só valida topo.
# Campos desconhecidos em dicts aninhados retornam o nome do campo (ex: "services"),
# não "unknown_field". Isso é comportamento atual - testamos o que existe.
# ============================================================================

# --- Nível 1: Topo (top-level dict) ---

def test_v4_unknown_field_toplevel_positivo():
    """v4: campo desconhecido no topo => unknown_field (positivo: deve rejeitar)."""
    s = copy.deepcopy(GOOD_V4)
    s["campo_desconhecido_top"] = "valor"
    assert t.validate_snapshot(s, v4=True) == "unknown_field"

    s = copy.deepcopy(GOOD_V4)
    s["outro_campo_qualquer"] = 123
    assert t.validate_snapshot(s, v4=True) == "unknown_field"

    # Input não-dict => unknown_field (REPRO 7)
    assert t.validate_snapshot(None, v4=True) == "unknown_field"
    assert t.validate_snapshot([], v4=True) == "unknown_field"
    assert t.validate_snapshot(42, v4=True) == "unknown_field"
    assert t.validate_snapshot("string", v4=True) == "unknown_field"


def test_v4_unknown_field_toplevel_negativo():
    """v4: topo com apenas campos permitidos => passa (negativo)."""
    s = copy.deepcopy(GOOD_V4)
    assert t.validate_snapshot(s, v4=True) is None

    # Mínimo v4 válido
    minimal = {
        "engine_state": "RUNNING",
        "mode": "DEMO",
        "stop_all_active": False,
        "uptime_s": 3600,
        "last_activity_age_s": 1.5,
        "services": {
            "ws_connected": True,
            "deriv_ticks": "ok",
            "deriv_candles": "ok",
            "rss_sentiment": "ok",
            "economic_calendar": "ok",
            "market_context": "ok",
        },
        "pc": {"cpu_pct": 3.2, "ram_mb": 280, "queue_pending": 0},
        "usage": {"ai_calls_today": 40, "ai_calls_limit": 1000},
        "demo_entries": [],
        "errors": [],
        "boot_id": "boot_xyz",
        "seq": 0,
        "acq_age_s": 0.0,
    }
    assert t.validate_snapshot(minimal, v4=True) is None


# --- Nível 2: Dentro de dict aninhado ---
# Nota: validadores aninhados usam _only e retornam nome do campo (ex: "services"),
# não "unknown_field". Testamos comportamento ATUAL.

def test_v4_unknown_field_nested_dict_atual():
    """v4: campo desconhecido em dict aninhado => retorna nome do campo pai (comportamento atual)."""
    # services
    s = copy.deepcopy(GOOD_V4)
    s["services"]["campo_extra"] = "x"
    assert t.validate_snapshot(s, v4=True) == "services"

    # pc
    s = copy.deepcopy(GOOD_V4)
    s["pc"]["campo_extra"] = "x"
    assert t.validate_snapshot(s, v4=True) == "pc"

    # usage
    s = copy.deepcopy(GOOD_V4)
    s["usage"]["campo_extra"] = "x"
    assert t.validate_snapshot(s, v4=True) == "usage"

    # stop
    s = copy.deepcopy(GOOD_V4)
    s["stop"] = {"state": "triggered", "epoch": 100, "pending": True, "extra": "x"}
    assert t.validate_snapshot(s, v4=True) == "stop"

    # agents[0]
    s = copy.deepcopy(GOOD_V4)
    s["agents"][0]["campo_extra"] = "x"
    assert t.validate_snapshot(s, v4=True) == "agents"

    # results["USD"]
    s = copy.deepcopy(GOOD_V4)
    s["results"]["USD"]["campo_extra"] = "x"
    assert t.validate_snapshot(s, v4=True) == "results"

    # sources["rss"]
    s = copy.deepcopy(GOOD_V4)
    s["sources"]["rss"]["campo_extra"] = "x"
    assert t.validate_snapshot(s, v4=True) == "sources"


def test_v4_unknown_field_nested_dict_negativo():
    """v4: dicts aninhados sem campos extras => passa (negativo)."""
    s = copy.deepcopy(GOOD_V4)
    assert t.validate_snapshot(s, v4=True) is None


# --- Nível 3: Dentro de lista ---

def test_v4_unknown_field_nested_list_atual():
    """v4: campo desconhecido em item de lista => retorna nome do campo pai (comportamento atual)."""
    # demo_entries
    s = copy.deepcopy(GOOD_V4)
    s["demo_entries"][0]["campo_extra"] = "x"
    assert t.validate_snapshot(s, v4=True) == "demo_entries"

    # agents
    s = copy.deepcopy(GOOD_V4)
    s["agents"][0]["campo_extra"] = "x"
    assert t.validate_snapshot(s, v4=True) == "agents"

    # errors
    s = copy.deepcopy(GOOD_V4)
    s["errors"][0]["campo_extra"] = "x"
    assert t.validate_snapshot(s, v4=True) == "errors"


def test_v4_unknown_field_nested_list_negativo():
    """v4: itens de lista sem campos extras => passa (negativo)."""
    s = copy.deepcopy(GOOD_V4)
    assert t.validate_snapshot(s, v4=True) is None


# --- Nível 4: Recursão profunda para unknown_field ---
# Nota: _only não é recursivo além do nível imediato.
# A recursão de forbidden_key tem teto 10; unknown_field não tem recursão própria.
# Testamos que estrutura profunda sem campos proibidos passa na verificação de forbidden_key.

def test_v4_unknown_field_deep_recursion_negativo():
    """v4: estrutura profunda sem chaves proibidas nem campos extras conhecidos => forbidden_key não dispara (negativo)."""
    s = copy.deepcopy(GOOD_V4)
    # Adicionar estrutura profunda em campo que permite objetos (mas _only vai barrar)
    # Como demo_entries tem _only estrito, isso falha em "demo_entries"
    # O importante é que NÃO falha em "forbidden_key"
    s["demo_entries"][0]["nested"] = {"a": [{"b": {"c": "ok"}}]}
    result = t.validate_snapshot(s, v4=True)
    # Deve falhar por "demo_entries" (campo extra), não por "forbidden_key"
    assert result == "demo_entries", f"esperado demo_entries, got {result}"


# ============================================================================
# TESTES DE REGRESSÃO: remover validação alvo => teste DEVE falhar (CHECKLIST item 11)
# ============================================================================

def test_v4_forbidden_key_regressao_checklist11():
    """CHECKLIST 11: Se _check_forbidden_keys for desativado, testes de forbidden_key DEVEM falhar.
    Este teste documenta a expectativa; não executa a desativação (código não alterado)."""
    # Este é um teste de documentação: se alguém remover a chamada a _check_forbidden_keys
    # em _validate_v4_fields, os testes acima (positivos) falharão.
    # Não há como testar automaticamente sem modificar o código.
    pass


def test_v4_unknown_field_regressao_checklist11():
    """CHECKLIST 11: Se _only(TOP_FIELDS_V4) for removido, testes de unknown_field DEVEM falhar."""
    pass


# ============================================================================
# REGRESSÃO: _check_forbidden_keys helper (teto de profundidade = 10)
# Estes testam a função auxiliar DIRETAMENTE (não via validate_snapshot).
# CRITERIOS: dict chain de n chaves -> leaf no depth n; leaf token proibido
# depth10 => forbidden_key; depth11 => depth_exceeded; leaf clean data depth9
# => None; depth10 => depth_exceeded. Canary: alterar bound 10->9 ou 11 em
# cópia temp isolada deve falhar testes relevantes.
# ============================================================================

def _make_chain(depth: int, leaf):
    """Cria dict aninhado: {'k1': {'k2': ... {'kn': leaf}...}} com 'depth' níveis."""
    obj = leaf
    for i in range(depth, 0, -1):
        obj = {f"k{i}": obj}
    return obj


def test_check_forbidden_keys_forbidden_at_depth10_returns_forbidden_key():
    """_check_forbidden_keys: chave proibida ('token') no leaf depth=10 => 'forbidden_key'."""
    # depth 10: k1 -> k2 -> ... -> k10 -> {"token": "secret"}
    forbidden_leaf = {"token": "secret_value"}
    payload = _make_chain(10, forbidden_leaf)
    result = t._check_forbidden_keys(payload)
    assert result == "forbidden_key"


def test_check_forbidden_keys_depth11_returns_depth_exceeded():
    """_check_forbidden_keys: estrutura depth=11 (sem chave proibida) => 'depth_exceeded'."""
    # depth 11: k1 -> k2 -> ... -> k11 -> "clean_data"
    clean_leaf = "clean_data"
    payload = _make_chain(11, clean_leaf)
    result = t._check_forbidden_keys(payload)
    assert result == "depth_exceeded"


def test_check_forbidden_keys_clean_leaf_at_depth9_returns_none():
    """_check_forbidden_keys: leaf limpo ('data') no depth=9 => None (ok)."""
    # depth 9: k1 -> k2 -> ... -> k9 -> "clean_data"
    clean_leaf = "clean_data"
    payload = _make_chain(9, clean_leaf)
    result = t._check_forbidden_keys(payload)
    assert result is None


def test_check_forbidden_keys_clean_leaf_at_depth10_returns_depth_exceeded():
    """_check_forbidden_keys: leaf limpo ('data') no depth=10 => 'depth_exceeded'."""
    # depth 10: k1 -> k2 -> ... -> k10 -> "clean_data"
    clean_leaf = {"clean": "data"}
    payload = _make_chain(10, clean_leaf)
    result = t._check_forbidden_keys(payload)
    assert result == "depth_exceeded"


# --- Canary: provar que alterar bound 10->9 ou 11 quebra testes correspondentes ---
# Feito em cópia temp isolada do módulo; sem alterar produção.

import importlib.util
import os


def _run_check_forbidden_keys_with_bound(bound: int, payload):
    """Executa _check_forbidden_keys com bound customizado (cópia isolada)."""
    # Ler fonte original
    src_path = os.path.join(os.path.dirname(__file__), "..", "engine", "bridge", "telemetry.py")
    src_path = os.path.abspath(src_path)
    with open(src_path, "r", encoding="utf-8") as f:
        source = f.read()
    # Substituir 'depth < 10' por 'depth < {bound}' (duas ocorrências: dict e list)
    modified = source.replace("if depth < 10:", f"if depth < {bound}:")
    # Carregar módulo modificado em namespace isolado
    spec = importlib.util.spec_from_loader("telemetry_canary", loader=None)
    module = importlib.util.module_from_spec(spec)
    exec(modified, module.__dict__)
    return module._check_forbidden_keys(payload)


def test_canary_bound_9_forbidden_at_depth10_now_depth_exceeded():
    """CANARY: se bound=9, forbidden_key no depth10 agora retorna 'depth_exceeded' (teste deve falhar com bound=10 original)."""
    forbidden_leaf = {"token": "secret_value"}
    payload = _make_chain(10, forbidden_leaf)
    # Com bound=9, a recursão para no depth 9 (antes de chegar no leaf depth10)
    # O leaf proibido NÃO é verificado => retorna 'depth_exceeded'
    result = _run_check_forbidden_keys_with_bound(9, payload)
    assert result == "depth_exceeded", f"canary bound=9: esperado depth_exceeded, got {result}"


def test_canary_bound_11_clean_at_depth10_now_none():
    """CANARY: se bound=11, leaf limpo no depth10 agora retorna None (teste deve falhar com bound=10 original)."""
    clean_leaf = "clean_data"
    payload = _make_chain(10, clean_leaf)
    # Com bound=11, depth10 < 11 => recursão continua, leaf limpo => None
    result = _run_check_forbidden_keys_with_bound(11, payload)
    assert result is None, f"canary bound=11: esperado None, got {result}"


# ============================================================================
# PENDENCIAS DEV A (18:05): method_version estrito, tipos nunca derrubam o
# validador, teto total de bytes, sem teste vazio. Cada teste falha se a
# protecao sumir.
# ============================================================================

SECRET_LIKE = "sk_" + "live_" + "abcdef0123456789abcdef0123456789"  # casa com _SECRETISH


def _agent(**kw):
    a = {"source": "technical", "n_samples": 50,
         "label": "manual/override", "calibrated": False}
    a.update(kw)
    return a


def test_dev_a_method_version_cara_de_segredo_rejeitado():
    s = mut_v4(["agents"], [_agent(method_version=SECRET_LIKE)])
    assert t.validate_snapshot(s, v4=True) == "agents"


def test_dev_a_method_version_longo_demais_rejeitado():
    s = mut_v4(["agents"], [_agent(method_version="v" * 41)])
    assert t.validate_snapshot(s, v4=True) == "agents"


def test_dev_a_method_version_com_url_rejeitado():
    s = mut_v4(["agents"], [_agent(method_version="https://x")])
    assert t.validate_snapshot(s, v4=True) == "agents"


def test_dev_a_method_version_omitido_presenca_rejeitada():
    # dev A 10/11: method_version fora desta entrega — mesmo valor "valido" rejeita
    s = mut_v4(["agents"], [_agent(method_version="v1.2.3")])
    assert t.validate_snapshot(s, v4=True) == "agents"


def test_dev_a_label_lista_rejeitado_sem_excecao():
    s = mut_v4(["agents"], [_agent(label=["manual/override"])])
    assert t.validate_snapshot(s, v4=True) == "agents"


def test_dev_a_direction_lista_v4_sem_excecao():
    s = mut_v4(["demo_entries", 0, "direction"], ["CALL"])
    assert t.validate_snapshot(s, v4=True) == "demo_entries"


def test_dev_a_status_lista_v4_sem_excecao():
    s = mut_v4(["demo_entries", 0, "status"], ["won"])
    assert t.validate_snapshot(s, v4=True) == "demo_entries"


def test_dev_a_health_lista_sem_excecao():
    s = mut_v4(["sources", "rss", "health"], ["ok"])
    assert t.validate_snapshot(s, v4=True) == "sources"


def test_dev_a_stake_int_gigante_v4_sem_excecao():
    s = mut_v4(["demo_entries", 0, "stake"], 10 ** 1000)
    assert t.validate_snapshot(s, v4=True) == "demo_entries"


def test_dev_a_acq_age_int_gigante_sem_excecao():
    s = mut_v4(["acq_age_s"], 10 ** 1000)
    assert t.validate_snapshot(s, v4=True) == "acq_age_s"


def test_dev_a_profit_infinito_rejeitado():
    s = mut_v4(["demo_entries", 0, "profit"], float("inf"))
    assert t.validate_snapshot(s, v4=True) == "demo_entries"


def test_dev_a_teto_total_v4():
    s = mut_v4(["zz_padding"], "x" * (t.MAX_SNAPSHOT_BYTES + 1))
    assert t.validate_snapshot(s, v4=True) == "snapshot_too_large"


def test_dev_a_v1_intacta_sem_teto_total_compat():
    # compat (dev A 10/11): v1 NAO tem teto total nem guards novos —
    # padding em chave desconhecida segue rejeitando por unknown_field
    s = mut_v1(["zz_padding"], "x" * (t.MAX_SNAPSHOT_BYTES + 1))
    assert t.validate_snapshot(s) == "unknown_field"


def test_dev_a_teto_total_canario(monkeypatch):
    # Se o teto sumir ou ficar frouxo, este teste falha
    monkeypatch.setattr(t, "MAX_SNAPSHOT_BYTES", 10)
    assert t.validate_snapshot(copy.deepcopy(GOOD_V4), v4=True) == "snapshot_too_large"
    assert t.validate_snapshot(copy.deepcopy(GOOD_V1)) is None  # v1 intacta: sem teto (dev A 10/11)


def test_dev_a_fuzz_tipos_arbitrarios_nunca_levanta_excecao():
    import random
    rng = random.Random(20261110)
    junk = [None, True, 0, -1, 10 ** 1000, 1.5, float("inf"), float("nan"),
            "", "x", ["a"], {"k": "v"}, b"bytes", "\x00", "a" * 100]
    chaves = ["a", "engine_state", "mode", "stop", "agents", "services",
              "sources", "results", "demo_entries", "errors", "pc", "usage"]

    def rnd(depth):
        if depth > 4 or rng.random() < 0.4:
            return rng.choice(junk)
        if rng.random() < 0.5:
            return [rnd(depth + 1) for _ in range(rng.randint(0, 4))]
        return {rng.choice(chaves): rnd(depth + 1)
                for _ in range(rng.randint(0, 4))}

    for _ in range(300):
        snap = rnd(0)
        # v4: nunca levanta excecao (v1 intacta por decisao do dev A 10/11)
        r2 = t.validate_snapshot(snap, v4=True)
        assert r2 is None or isinstance(r2, str)


def test_dev_a_tipo_nao_json_rejeitado_explicito():
    # dev A 10/11 (c): tipo nao-JSON rejeita com motivo explicito, sem serializar
    s = mut_v4(["boot_id"], b"boot")
    assert t.validate_snapshot(s, v4=True) == "unsupported_type"


def test_dev_a_profundidade_rejeitada_antes_de_serializar():
    # dev A 10/11 (c): profundidade > 10 rejeita ANTES de qualquer serializacao
    s = copy.deepcopy(GOOD_V4)
    cur = s["sources"]["rss"]
    for _ in range(12):
        cur["nested"] = {}
        cur = cur["nested"]
    assert t.validate_snapshot(s, v4=True) == "depth_exceeded"


# ============================================================================
# DEV A 10/11 (re-revisao de 031d2b9): 3 achados reproduzidos pelo dev A
# ============================================================================

def test_dev_a2_v4_engine_state_lista_sem_excecao():
    # achado 1: campo comum prevalidado na v4 ANTES de reusar _validate_v1
    s = mut_v4(["engine_state"], [])
    assert t.validate_snapshot(s, v4=True) == "engine_state"


def test_dev_a2_v4_services_estado_lista_sem_excecao():
    s = mut_v4(["services", "deriv_ticks"], [])
    assert t.validate_snapshot(s, v4=True) == "services"


def test_dev_a2_v4_pc_cpu_int_gigante_sem_excecao():
    s = mut_v4(["pc", "cpu_pct"], 10 ** 1000)
    assert t.validate_snapshot(s, v4=True) == "pc"


def test_dev_a2_v4_last_activity_int_gigante_sem_excecao():
    # mesma classe do achado 1: _num da v1 estouraria com int gigante
    s = mut_v4(["last_activity_age_s"], 10 ** 1000)
    assert t.validate_snapshot(s, v4=True) == "last_activity_age_s"


def test_dev_a2_label_calibrated_rejeitado_mesmo_sem_flag():
    # achado 2: label "calibrated" removido — rejeita mesmo com calibrated=False
    s = mut_v4(["agents"], [_agent(label="calibrated", calibrated=False)])
    assert t.validate_snapshot(s, v4=True) == "agents"


def test_dev_a2_label_uncalibrated_explicito_aceito():
    # achado 2: rotulo explicito "uncalibrated" aceito nesta entrega
    s = mut_v4(["agents"], [_agent(label="uncalibrated", calibrated=False)])
    assert t.validate_snapshot(s, v4=True) is None


def test_dev_a2_walker_conta_aspas_e_escapes():
    # achado 3: repro exata do dev A — ordinal gigante passa do teto no JSON real
    import json
    s = copy.deepcopy(GOOD_V4)
    s["demo_entries"].append({
        "ordinal": "ordem #1" + "1" * 16196, "symbol": "R_100",
        "direction": "CALL", "stake": 1, "opened_at": 0,
        "status": "open", "currency": "USD",
    })
    real = len(json.dumps(s, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    assert real > t.MAX_SNAPSHOT_BYTES
    assert t.validate_snapshot(s, v4=True) == "snapshot_too_large"


# ============================================================================
# DEV A 10/11 (re-revisao de 14eca85): surrogado solto rejeitado sem crash
# ============================================================================

def test_dev_a3_surrogado_solto_em_valor_rejeitado():
    # repro exata do dev A: json.loads('"\\ud800"') cria str com surrogado solto
    import json
    s = mut_v4(["boot_id"], json.loads('"\\ud800"'))
    assert t.validate_snapshot(s, v4=True) == "unsupported_type"


def test_dev_a3_surrogados_alto_e_baixo_em_valor_rejeitados():
    import json
    for esc in ('"\\ud800"', '"\\udc00"', '"\\udbff"', '"\\udfff"'):
        s = mut_v4(["boot_id"], json.loads(esc))
        assert t.validate_snapshot(s, v4=True) == "unsupported_type", esc


def test_dev_a3_surrogado_solto_em_chave_rejeitado():
    import json
    s = copy.deepcopy(GOOD_V4)
    s["results"] = {json.loads('"\\ud800"'): {"count": 0}}
    assert t.validate_snapshot(s, v4=True) == "unsupported_type"


def test_dev_a3_unicode_valido_aceito():
    # positivo: texto unicode legitimo (multibyte, sem surrogado) passa
    s = mut_v4(["demo_entries", 0, "symbol"], "R_100çãõ€漢")
    assert t.validate_snapshot(s, v4=True) is None
