"""Issue #269 (decisão registrada 09/12): latches http_404/403/429 e
ParseError (antes terminais) ganham retentativa com cooldown (6h) e o
mesmo teto persistido por fonte; o servico de news da producao passa a
rodar o destrave entre rodadas. Sem retry infinito: persistindo o erro,
o latch fica de vez apos o teto. Tudo local: tmp_path, relogio inteiro,
zero rede.
"""
import inspect
import json
import sqlite3

import pytest

import scripts.news_runtime_service as news_service
from engine.jobs.rss_recovery import (
    DEFAULT_HTTP_LATCH_COOLDOWN_S,
    HTTP_RETRY_LATCHES,
    MAX_UNLATCH_PER_SOURCE,
    recover,
    unlatch_http_cooldown,
)

NOW = 1_800_000_000  # epoch futuro fixo, determinístico
CD = DEFAULT_HTTP_LATCH_COOLDOWN_S


def _status(tmp_path, sources):
    p = tmp_path / "status.json"
    p.write_text(json.dumps({
        "active": False, "stop_reason": None,
        "checked_at": "2027-01-01T00:00:00+00:00",
        "sources": sources,
    }))
    return p


def _fonte(status, *, last_attempt=None, unlatch_count=None):
    d = {"status": status, "requests": 5, "items": 0, "last_success": None}
    if last_attempt is not None:
        d["last_attempt"] = last_attempt
    if unlatch_count is not None:
        d["unlatch_count"] = unlatch_count
    return d


def _json(path):
    return json.loads(path.read_text())


def _mirror_count(db, source):
    conn = sqlite3.connect(str(db))
    try:
        row = conn.execute(
            "SELECT unlatch_count FROM rss_recovery_state WHERE source=?",
            (source,)).fetchone()
    finally:
        conn.close()
    return row[0] if row else None


def test_classes_do_retry_e_cooldown_default():
    assert HTTP_RETRY_LATCHES == frozenset({
        "latched_http_404", "latched_http_403", "latched_http_429",
        "latched_ParseError",
    })
    assert CD == 6 * 3600


def test_http_404_apos_cooldown_destrava(tmp_path):
    db = tmp_path / "db.sqlite"
    st = _status(tmp_path, {"federal_reserve": _fonte(
        "latched_http_404", last_attempt=NOW - CD - 1)})
    actions = unlatch_http_cooldown(db, st, now=NOW)
    assert actions == {"federal_reserve": "retry_pending"}
    depois = _json(st)["sources"]["federal_reserve"]
    assert depois["status"] == "recovered_retry_pending"
    assert depois["unlatch_count"] == 1
    assert _mirror_count(db, "federal_reserve") == 1


def test_dentro_do_cooldown_nao_destrava(tmp_path):
    db = tmp_path / "db.sqlite"
    st = _status(tmp_path, {"federal_reserve": _fonte(
        "latched_http_404", last_attempt=NOW - 100)})
    actions = unlatch_http_cooldown(db, st, now=NOW)
    assert actions == {"federal_reserve": "kept_latched_cooldown"}
    depois = _json(st)["sources"]["federal_reserve"]
    assert depois["status"] == "latched_http_404"
    assert "unlatch_count" not in depois
    assert _mirror_count(db, "federal_reserve") is None


def test_fronteira_exata_do_cooldown(tmp_path):
    db = tmp_path / "db.sqlite"
    st = _status(tmp_path, {
        "venceu": _fonte("latched_http_403", last_attempt=NOW - CD),
        "falta1s": _fonte("latched_http_403", last_attempt=NOW - CD + 1),
    })
    actions = unlatch_http_cooldown(db, st, now=NOW)
    assert actions == {"venceu": "retry_pending",
                       "falta1s": "kept_latched_cooldown"}


def test_teto_por_fonte_mesmo_com_cooldown_vencido(tmp_path):
    db = tmp_path / "db.sqlite"
    st = _status(tmp_path, {"ecb": _fonte(
        "latched_http_404", last_attempt=NOW - CD - 1,
        unlatch_count=MAX_UNLATCH_PER_SOURCE)})
    actions = unlatch_http_cooldown(db, st, now=NOW)
    assert actions == {"ecb": "kept_latched_cap"}
    assert _json(st)["sources"]["ecb"]["status"] == "latched_http_404"


def test_teto_apos_tres_destraves_http(tmp_path):
    db = tmp_path / "db.sqlite"
    st = _status(tmp_path, {"boj": _fonte("latched_ParseError")})
    for rodada in range(1, MAX_UNLATCH_PER_SOURCE + 2):
        if rodada > 1:
            data = _json(st)
            # simula falha repetida: o runtime recoloca o latch
            data["sources"]["boj"]["status"] = "latched_ParseError"
            st.write_text(json.dumps(data))
        actions = unlatch_http_cooldown(db, st, now=NOW + rodada)
    assert actions == {"boj": "kept_latched_cap"}
    assert _mirror_count(db, "boj") == MAX_UNLATCH_PER_SOURCE


def test_sem_last_attempt_elegivel_o_teto_limita(tmp_path):
    db = tmp_path / "db.sqlite"
    st = _status(tmp_path, {"rba_media": _fonte("latched_http_403")})
    actions = unlatch_http_cooldown(db, st, now=NOW)
    assert actions == {"rba_media": "retry_pending"}


def test_classes_terminais_e_rede_intocadas(tmp_path):
    db = tmp_path / "db.sqlite"
    st = _status(tmp_path, {
        "a": _fonte("latched_http_500", last_attempt=NOW - CD - 1),
        "b": _fonte("latched_no_valid_items", last_attempt=NOW - CD - 1),
        "c": _fonte("latched_response_size", last_attempt=NOW - CD - 1),
        "d": _fonte("latched_ConnectTimeout", last_attempt=NOW - CD - 1),
        "e": _fonte("latched_deadline", last_attempt=NOW - CD - 1),
    })
    assert unlatch_http_cooldown(db, st, now=NOW) == {}
    sources = _json(st)["sources"]
    for nome, original in (("a", "latched_http_500"),
                           ("b", "latched_no_valid_items"),
                           ("c", "latched_response_size"),
                           ("d", "latched_ConnectTimeout"),
                           ("e", "latched_deadline")):
        assert sources[nome]["status"] == original


def test_crash_reemite_sem_cobrar_e_sem_cooldown(tmp_path):
    db = tmp_path / "db.sqlite"
    st = _status(tmp_path, {"ecb": _fonte("latched_http_404")})
    assert unlatch_http_cooldown(db, st, now=NOW) == {"ecb": "retry_pending"}
    # crash entre o commit do espelho e a escrita do JSON: o JSON volta
    # latched e SEM o contador; a tentativa ja foi paga no espelho.
    data = _json(st)
    data["sources"]["ecb"] = _fonte("latched_http_404",
                                    last_attempt=NOW + 10)
    st.write_text(json.dumps(data))
    actions = unlatch_http_cooldown(db, st, now=NOW + 20)
    assert actions == {"ecb": "retry_pending_repaid"}
    depois = _json(st)["sources"]["ecb"]
    assert depois["status"] == "recovered_retry_pending"
    assert depois["unlatch_count"] == 1  # reemite sem cobrar de novo
    assert _mirror_count(db, "ecb") == 1


def test_recover_reporta_unlatched_http_separado(tmp_path):
    db = tmp_path / "db.sqlite"
    st = _status(tmp_path, {
        "ecb": _fonte("latched_http_404", last_attempt=NOW - CD - 1),
        "fed": _fonte("latched_deadline"),
    })
    report = recover(db_path=db, status_path=st, now=NOW)
    assert report["ready"] is True
    assert report["unlatched_http"] == {"ecb": "retry_pending"}
    assert report["unlatched"] == {"fed": "retry_pending"}


def test_validacao_de_parametros(tmp_path):
    db = tmp_path / "db.sqlite"
    st = _status(tmp_path, {})
    for ruim in (-1, 7 * 86400 + 1, "3600", 3.5):
        with pytest.raises(ValueError):
            unlatch_http_cooldown(db, st, now=NOW, cooldown_s=ruim)
    with pytest.raises(ValueError):
        unlatch_http_cooldown(db, st, now=-1)


def test_servico_de_producao_chama_o_destrave_entre_rodadas():
    src = inspect.getsource(news_service)
    assert "rss_recovery.unlatch_http_cooldown(" in src
    assert "from engine.jobs import rss_recovery" in src
