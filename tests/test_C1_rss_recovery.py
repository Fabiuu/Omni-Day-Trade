"""Frente C: recuperação local da ingestão RSS (engine/jobs/rss_recovery.py).

Tudo local: tmp_path, relógio inteiro injetado, zero rede.
"""
import json
import sqlite3

import pytest

from engine.jobs import rss_recovery
from engine.jobs.rss_recovery import (
    MAX_UNLATCH_PER_SOURCE,
    check_db,
    classify_status,
    enforce_retention,
    recover,
    unlatch_transient,
)

NOW = 1_800_000_000  # epoch futuro fixo, determinístico

DDL = ("CREATE TABLE source_items(source TEXT,link TEXT,title TEXT,"
       "published_epoch INTEGER,fetched_at INTEGER,attribution TEXT,"
       "PRIMARY KEY(source,link))")


def _seed_db(path, rows):
    conn = sqlite3.connect(str(path))
    conn.execute(DDL)
    conn.executemany("INSERT INTO source_items VALUES(?,?,?,?,?,?)", rows)
    conn.commit()
    conn.close()


def _row(source="fed", link="https://ex.com/1", published=NOW - 100, fetched=NOW - 50):
    return (source, link, "titulo", published, fetched, "Fonte")


def _write_status(path, *, active, checked_at, sources=None):
    payload = {
        "active": active,
        "stop_reason": None,
        "checked_at": checked_at,
        "sources": sources if sources is not None else {
            "federal_reserve": {"status": "ok", "requests": 3, "items": 1,
                                "last_success": NOW - 100},
        },
    }
    path.write_text(json.dumps(payload))
    return payload


# --- classify_status -------------------------------------------------------

def test_sem_status_anterior(tmp_path):
    assert classify_status(tmp_path / "status.json", now=NOW) == "no_previous_status"


def test_status_invalido_json_quebrado(tmp_path):
    path = tmp_path / "status.json"
    path.write_text("{nao e json")
    assert classify_status(path, now=NOW) == "invalid_status"


def test_status_invalido_sem_sources(tmp_path):
    path = tmp_path / "status.json"
    path.write_text(json.dumps({"active": False, "checked_at": "x"}))
    assert classify_status(path, now=NOW) == "invalid_status"


def test_status_symlink_recusado(tmp_path):
    real = tmp_path / "real.json"
    _write_status(real, active=False, checked_at="2027-01-14T00:00:00+00:00")
    link = tmp_path / "status.json"
    link.symlink_to(real)
    assert classify_status(link, now=NOW) == "invalid_status"


def test_parada_limpa(tmp_path):
    path = tmp_path / "status.json"
    _write_status(path, active=False, checked_at="2027-01-14T00:00:00+00:00")
    assert classify_status(path, now=NOW) == "clean_stop"


def test_ativo_fresco_e_possivelmente_rodando(tmp_path):
    path = tmp_path / "status.json"
    # checked_at 60s atrás: fresco demais para assumir crash
    _write_status(path, active=True,
                  checked_at="2027-01-14T22:39:40+00:00")  # NOW-20... ajustado abaixo
    # regrava com checked_at exato NOW-20
    _write_status(path, active=True, checked_at=_iso(NOW - 20))
    assert classify_status(path, now=NOW) == "possibly_running"


def test_ativo_velho_e_interrompido(tmp_path):
    path = tmp_path / "status.json"
    _write_status(path, active=True, checked_at=_iso(NOW - 7200))
    assert classify_status(path, now=NOW) == "interrupted"


def test_ativo_com_checked_at_futuro_vira_interrompido(tmp_path):
    path = tmp_path / "status.json"
    _write_status(path, active=True, checked_at=_iso(NOW + 99999))
    # timestamp futuro não prova processo vivo; conservador: interrompido
    assert classify_status(path, now=NOW) == "interrupted"


def _iso(epoch):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat()


# --- check_db ---------------------------------------------------------------

def test_db_ausente(tmp_path):
    assert check_db(tmp_path / "x.db") == "missing"


def test_db_ok(tmp_path):
    db = tmp_path / "x.db"
    _seed_db(db, [_row()])
    assert check_db(db) == "ok"


def test_db_sem_tabela(tmp_path):
    db = tmp_path / "x.db"
    sqlite3.connect(str(db)).close()
    assert check_db(db) == "ok_sem_tabela"


def test_db_corrompido(tmp_path):
    db = tmp_path / "x.db"
    db.write_bytes(b"isto nao e sqlite" * 100)
    assert check_db(db) == "corrupt"


# --- recover: fluxo completo ------------------------------------------------

def test_recover_do_zero_fica_pronto(tmp_path):
    report = recover(db_path=tmp_path / "db.sqlite",
                     status_path=tmp_path / "status.json", now=NOW)
    assert report["ready"] is True
    assert report["previous_status"] == "no_previous_status"
    assert report["previous_db"] == "missing"
    assert report["retention"]["status"] == "sem_tabela"
    assert report["orders"] is False and report["model_calls"] is False
    assert report["external_calls"] is False
    assert report["quarantine"] is None


def test_recover_status_invalido_vai_para_quarentena(tmp_path):
    status = tmp_path / "status.json"
    status.write_text("lixo{{{")
    report = recover(db_path=tmp_path / "db.sqlite", status_path=status, now=NOW)
    assert report["ready"] is True
    nome = report["quarantine"]
    assert nome and nome.startswith("status.json.invalid-")
    # original movido, conteúdo preservado (nunca apagado)
    assert not status.exists()
    assert (tmp_path / nome).read_text() == "lixo{{{"


def test_recover_interrompido_preserva_linhas(tmp_path):
    db = tmp_path / "db.sqlite"
    _seed_db(db, [_row()])
    status = tmp_path / "status.json"
    _write_status(status, active=True, checked_at=_iso(NOW - 7200))
    report = recover(db_path=db, status_path=status, now=NOW)
    assert report["ready"] is True
    assert report["previous_status"] == "interrupted"
    depois = json.loads(status.read_text())
    assert depois["active"] is False
    assert depois["stop_reason"] == "interrupted_recovered"
    assert depois["recovered_interrupted_at"] == NOW
    conn = sqlite3.connect(str(db))
    assert conn.execute("SELECT COUNT(*) FROM source_items").fetchone()[0] == 1
    conn.close()


def test_recover_possivelmente_rodando_nao_muta_nada(tmp_path):
    db = tmp_path / "db.sqlite"
    _seed_db(db, [_row()])
    status = tmp_path / "status.json"
    _write_status(status, active=True, checked_at=_iso(NOW - 10))
    antes_db = db.read_bytes()
    antes_status = status.read_bytes()
    report = recover(db_path=db, status_path=status, now=NOW)
    assert report["ready"] is False
    assert report["previous_status"] == "possibly_running"
    assert report["actions"] == ["nenhuma:status_fresco_ativo"]
    assert db.read_bytes() == antes_db
    assert status.read_bytes() == antes_status


def test_recover_db_corrompido_quarentena_sem_apagar(tmp_path):
    db = tmp_path / "db.sqlite"
    conteudo = b"lixo binario" * 500
    db.write_bytes(conteudo)
    report = recover(db_path=db, status_path=tmp_path / "status.json", now=NOW)
    assert report["ready"] is True
    assert report["previous_db"] == "corrupt"
    nome = report["quarantine_db"]
    assert nome and nome.startswith("db.sqlite.corrupt-")
    assert (tmp_path / nome).read_bytes() == conteudo  # evidência preservada
    # retenção recria arquivo novo e vazio no caminho original
    assert db.exists()
    assert check_db(db) in ("ok_sem_tabela", "ok")


# --- retenção ---------------------------------------------------------------

def test_retencao_apaga_so_o_velho(tmp_path):
    db = tmp_path / "db.sqlite"
    _seed_db(db, [
        _row(link="https://ex.com/velho", published=NOW - 40 * 86400),
        _row(link="https://ex.com/novo", published=NOW - 3600),
    ])
    out = enforce_retention(db, now=NOW)
    assert out["status"] == "ok"
    assert out["deleted_old"] == 1
    assert out["deleted_overflow"] == 0
    assert out["remaining"] == 1
    conn = sqlite3.connect(str(db))
    assert conn.execute("SELECT link FROM source_items").fetchone()[0] == "https://ex.com/novo"
    conn.close()


def test_retencao_overflow_apaga_mais_antigos(tmp_path):
    db = tmp_path / "db.sqlite"
    rows = [_row(link=f"https://ex.com/{i}", published=NOW - 1000 + i)
            for i in range(150)]
    _seed_db(db, rows)
    out = enforce_retention(db, now=NOW, max_rows=100)
    assert out["deleted_overflow"] == 50
    assert out["remaining"] == 100
    conn = sqlite3.connect(str(db))
    links = {r[0] for r in conn.execute("SELECT link FROM source_items")}
    conn.close()
    assert "https://ex.com/0" not in links  # mais antigo foi embora
    assert "https://ex.com/149" in links


def test_retencao_valida_parametros(tmp_path):
    with pytest.raises(ValueError):
        enforce_retention(tmp_path / "x.db", now=NOW, max_rows=10000)
    with pytest.raises(ValueError):
        enforce_retention(tmp_path / "x.db", now=NOW, max_age_s=3600)
    with pytest.raises(ValueError):
        recover(db_path=tmp_path / "x.db", status_path=tmp_path / "s.json",
                now="agora")


# --- unlatch transitório ----------------------------------------------------

def _status_com_latches(tmp_path, latches):
    status = tmp_path / "status.json"
    sources = {name: {"status": st, "requests": 5, "items": 0,
                      "last_success": None}
               for name, st in latches.items()}
    _write_status(status, active=False, checked_at=_iso(NOW - 100), sources=sources)
    return status


def test_unlatch_so_transitorio(tmp_path):
    db = tmp_path / "db.sqlite"
    status = _status_com_latches(tmp_path, {
        "federal_reserve": "latched_deadline",
        "ecb": "latched_http_404",
    })
    actions = unlatch_transient(db, status, now=NOW)
    assert actions == {"federal_reserve": "retry_pending"}
    depois = json.loads(status.read_text())
    assert depois["sources"]["federal_reserve"]["status"] == "recovered_retry_pending"
    # latch terminal intocado
    assert depois["sources"]["ecb"]["status"] == "latched_http_404"


def test_unlatch_respeita_teto_por_fonte(tmp_path):
    db = tmp_path / "db.sqlite"
    status = _status_com_latches(tmp_path, {"ecb": "latched_TimeoutError"})
    for rodada in range(1, MAX_UNLATCH_PER_SOURCE + 2):
        # simula falha repetida: recoloca o latch a cada rodada
        if rodada > 1:
            data = json.loads(status.read_text())
            if data["sources"]["ecb"]["status"] == "recovered_retry_pending":
                data["sources"]["ecb"]["status"] = "latched_TimeoutError"
                status.write_text(json.dumps(data))
        actions = unlatch_transient(db, status, now=NOW + rodada)
    assert actions == {"ecb": "kept_latched_cap"}
    depois = json.loads(status.read_text())
    assert depois["sources"]["ecb"]["status"] == "latched_TimeoutError"


def test_unlatch_sem_status_retorna_vazio(tmp_path):
    assert unlatch_transient(tmp_path / "db.sqlite",
                             tmp_path / "status.json", now=NOW) == {}


def test_recover_unlatch_fluxo_completo(tmp_path):
    db = tmp_path / "db.sqlite"
    status = _status_com_latches(tmp_path, {"ecb": "latched_deadline"})
    report = recover(db_path=db, status_path=status, now=NOW)
    assert report["ready"] is True
    assert report["unlatched"] == {"ecb": "retry_pending"}


def test_nada_fabricado_sem_evidencia(tmp_path):
    # sem status e sem db: nenhum campo pode fingir contagem ou frescor
    report = recover(db_path=tmp_path / "db.sqlite",
                     status_path=tmp_path / "status.json", now=NOW)
    assert report["unlatched"] == {}
    assert report["retention"]["remaining"] == 0
    assert report["retention"]["status"] == "sem_tabela"
    assert report["previous_status"] == "no_previous_status"


# --- robustez adicional (marco 2) -------------------------------------------

def test_fronteira_stale_exata(tmp_path):
    path = tmp_path / "status.json"
    _write_status(path, active=True, checked_at=_iso(NOW - 1800))
    assert classify_status(path, now=NOW) == "possibly_running"
    _write_status(path, active=True, checked_at=_iso(NOW - 1801))
    assert classify_status(path, now=NOW) == "interrupted"


def test_active_ausente_ou_tipo_errado_e_invalido(tmp_path):
    path = tmp_path / "status.json"
    path.write_text(json.dumps({"checked_at": _iso(NOW), "sources": {}}))
    assert classify_status(path, now=NOW) == "invalid_status"
    path.write_text(json.dumps({"active": "sim", "checked_at": _iso(NOW),
                                "sources": {}}))
    assert classify_status(path, now=NOW) == "invalid_status"


def test_quarentena_colisao_de_nome_ganha_sufixo(tmp_path):
    primeiro = tmp_path / "a.db"
    primeiro.write_bytes(b"lixo" * 200)
    nome1 = rss_recovery.quarantine_file(primeiro, now=NOW, label="corrupt")
    primeiro.write_bytes(b"lixo2" * 200)
    nome2 = rss_recovery.quarantine_file(primeiro, now=NOW, label="corrupt")
    assert nome1 != nome2
    assert (tmp_path / nome1).exists() and (tmp_path / nome2).exists()


def test_quarentena_arquivo_inexistente_retorna_none(tmp_path):
    assert rss_recovery.quarantine_file(tmp_path / "nada.db", now=NOW,
                                        label="corrupt") is None
    with pytest.raises(ValueError):
        rss_recovery.quarantine_file(tmp_path / "x", now=NOW, label="outro")


def test_unlatch_ignora_entradas_malformadas(tmp_path):
    db = tmp_path / "db.sqlite"
    status = tmp_path / "status.json"
    _write_status(status, active=False, checked_at=_iso(NOW - 100), sources={
        "boa": {"status": "latched_deadline"},
        "quebrada": "não é dict",
        "sem_status": {"requests": 1},
    })
    actions = unlatch_transient(db, status, now=NOW)
    assert actions == {"boa": "retry_pending"}


def test_unlatch_status_quebrado_nao_explode(tmp_path):
    status = tmp_path / "status.json"
    status.write_text("{{{")
    assert unlatch_transient(tmp_path / "db.sqlite", status, now=NOW) == {}


def test_contagens_unlatch_persistem_no_banco(tmp_path):
    db = tmp_path / "db.sqlite"
    status = _status_com_latches(tmp_path, {"ecb": "latched_deadline"})
    unlatch_transient(db, status, now=NOW)
    conn = sqlite3.connect(str(db))
    row = conn.execute(
        "SELECT unlatch_count, last_unlatch_at FROM rss_recovery_state "
        "WHERE source='ecb'").fetchone()
    conn.close()
    assert row == (1, NOW)


# --- janela de crash espelho SQLite vs status JSON (achado do dev A) ------

def _espelho(db, source):
    conn = sqlite3.connect(str(db))
    row = conn.execute(
        "SELECT unlatch_count FROM rss_recovery_state WHERE source=?",
        (source,)).fetchone()
    conn.close()
    return row[0] if row else None


def test_crash_apos_commit_reemite_sem_cobrar(tmp_path):
    # Reproduz o achado: cobrança commitada no SQLite, crash antes da
    # reescrita do status JSON. A próxima recuperação NÃO pode cobrar de
    # novo nem deixar o retry pendente para sempre.
    db = tmp_path / "db.sqlite"
    status = _status_com_latches(tmp_path, {"ecb": "latched_TimeoutError"})
    assert unlatch_transient(db, status, now=NOW) == {"ecb": "retry_pending"}
    assert _espelho(db, "ecb") == 1
    # Simula o crash: o JSON volta ao estado anterior ao destrave, mas o
    # espelho já cobrou. O latch regravado NÃO carrega unlatch_count.
    status.write_text(json.dumps({
        "active": False, "stop_reason": None, "checked_at": _iso(NOW - 10),
        "sources": {"ecb": {"status": "latched_TimeoutError", "requests": 5,
                            "items": 0, "last_success": None}}}))
    actions = unlatch_transient(db, status, now=NOW + 1)
    assert actions == {"ecb": "retry_pending_repaid"}
    assert _espelho(db, "ecb") == 1  # sem segunda cobrança
    depois = json.loads(status.read_text())
    assert depois["sources"]["ecb"]["status"] == "recovered_retry_pending"
    assert depois["sources"]["ecb"]["unlatch_count"] == 1


def test_reemissao_repetida_nunca_cobra_de_novo(tmp_path):
    # Vários crashes seguidos na janela: no máximo UMA cobrança.
    db = tmp_path / "db.sqlite"
    status = _status_com_latches(tmp_path, {"ecb": "latched_TimeoutError"})
    unlatch_transient(db, status, now=NOW)
    for rodada in range(1, 5):
        data = json.loads(status.read_text())
        data["sources"]["ecb"] = {"status": "latched_TimeoutError",
                                  "requests": 5, "items": 0,
                                  "last_success": None}
        status.write_text(json.dumps(data))
        actions = unlatch_transient(db, status, now=NOW + rodada)
        assert actions == {"ecb": "retry_pending_repaid"}
    assert _espelho(db, "ecb") == 1


def test_episodio_novo_cobra_normalmente(tmp_path):
    # Runtime rodou de verdade e latchou de novo: o NewsRuntime preserva
    # unlatch_count no status, então as contagens chegam iguais e a nova
    # tentativa é cobrada (sem retry infinito).
    db = tmp_path / "db.sqlite"
    status = _status_com_latches(tmp_path, {"ecb": "latched_TimeoutError"})
    unlatch_transient(db, status, now=NOW)
    data = json.loads(status.read_text())
    data["checked_at"] = _iso(NOW + 50)
    data["sources"]["ecb"]["status"] = "latched_TimeoutError"  # mantém unlatch_count=1
    status.write_text(json.dumps(data))
    actions = unlatch_transient(db, status, now=NOW + 100)
    assert actions == {"ecb": "retry_pending"}
    assert _espelho(db, "ecb") == 2
    depois = json.loads(status.read_text())
    assert depois["sources"]["ecb"]["unlatch_count"] == 2


def test_teto_com_contagens_iguais_continua_valendo(tmp_path):
    db = tmp_path / "db.sqlite"
    status = _status_com_latches(tmp_path, {"ecb": "latched_deadline"})
    for rodada in range(MAX_UNLATCH_PER_SOURCE):
        data = json.loads(status.read_text())
        data["sources"]["ecb"]["status"] = "latched_deadline"
        status.write_text(json.dumps(data))
        unlatch_transient(db, status, now=NOW + rodada)
    data = json.loads(status.read_text())
    data["sources"]["ecb"]["status"] = "latched_deadline"
    status.write_text(json.dumps(data))
    actions = unlatch_transient(db, status, now=NOW + 99)
    assert actions == {"ecb": "kept_latched_cap"}
    assert _espelho(db, "ecb") == MAX_UNLATCH_PER_SOURCE


def test_unlatch_count_corrompido_no_json_vira_zero(tmp_path):
    db = tmp_path / "db.sqlite"
    status = _status_com_latches(tmp_path, {"ecb": "latched_TimeoutError"})
    data = json.loads(status.read_text())
    data["sources"]["ecb"]["unlatch_count"] = "muitos"  # tipo errado
    status.write_text(json.dumps(data))
    actions = unlatch_transient(db, status, now=NOW)
    assert actions == {"ecb": "retry_pending"}
    depois = json.loads(status.read_text())
    assert depois["sources"]["ecb"]["unlatch_count"] == 1


def test_retry_pending_nao_gera_nova_cobranca(tmp_path):
    # Fonte aguardando retry (recovered_retry_pending) não é relatch nem
    # nova cobrança: a recuperação não toca nela.
    db = tmp_path / "db.sqlite"
    status = _status_com_latches(tmp_path, {"ecb": "latched_TimeoutError"})
    unlatch_transient(db, status, now=NOW)
    actions = unlatch_transient(db, status, now=NOW + 1)
    assert actions == {}
    assert _espelho(db, "ecb") == 1
