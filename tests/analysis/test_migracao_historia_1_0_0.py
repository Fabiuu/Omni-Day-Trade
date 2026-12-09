"""Testes da migracao do historico 1.0.0 para 1.1.0.

Fixture nasce do schema vivo (tests/fixtures/omni_live_schema.sql):
se a migracao ler coluna/tabela que nao existe no banco vivo, o
teste quebra na hora (drift = falha alta). Sem rede, sem motor, sem
segredo. Epochs calculados a mao; cada trade tem o destino exato
esperado (incluido / corte / parada).
"""
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

from analysis import migracao_historia_1_0_0 as mig
from engine.storage.medidor_acerto import MEDIDOR_ACERTOS_DDL

SCHEMA_VIVO = Path(__file__).parent.parent / "fixtures" / "omni_live_schema.sql"

PAPER_DDL = """CREATE TABLE IF NOT EXISTS paper_positions (
    position_id TEXT PRIMARY KEY,
    symbol      TEXT NOT NULL,
    direction   TEXT NOT NULL,
    payout      REAL NOT NULL,
    decided_ts  INTEGER NOT NULL,
    entry_ts    INTEGER,
    entry_spot  REAL,
    duration_s  INTEGER NOT NULL,
    status      TEXT NOT NULL DEFAULT 'awaiting_entry',
    exit_ts     INTEGER,
    exit_spot   REAL,
    outcome     TEXT,
    latency_s   INTEGER,
    recorded_ts INTEGER
)"""


def _epoch(ano, mes, dia, hora, minuto=0):
    return int(datetime(ano, mes, dia, hora, minuto,
                        tzinfo=timezone.utc).timestamp())


# Corte: 2026-12-09 01:30 BRT = 04:30 UTC.
CORTE = _epoch(2026, 12, 9, 4, 30)
# HALT A: 2026-12-08 12:00 -> resume 14:00 UTC (fechado).
HALT_A_INICIO = _epoch(2026, 12, 8, 12)
HALT_A_FIM = _epoch(2026, 12, 8, 14)
# HALT B: 2026-12-08 20:00 -> resume 22:00 UTC (fechado).
HALT_B_INICIO = _epoch(2026, 12, 8, 20)
HALT_B_FIM = _epoch(2026, 12, 8, 22)
# HALT C: 2026-12-09 04:45 -> resume 06:00 UTC (fechado; cobre o
# corte para o teste de precedencia: T2 esta dentro dele E >= corte).
HALT_C_INICIO = _epoch(2026, 12, 9, 4, 45)
HALT_C_FIM = _epoch(2026, 12, 9, 6)


def _db_com_trades(tmp_path):
    """DB fake + work/ com jsonl. 10 ledger + 2 paper.

    Incluidos (6): T1, T4, T7, T8, T10, P1.
    Corte (3): T2, T3, P2. Parada (3): T5, T6, T9.
    """
    base = tmp_path / "inst"
    work = base / "work"
    data = base / "data"
    work.mkdir(parents=True)
    data.mkdir(parents=True)
    db = data / "omni.db"
    conn = sqlite3.connect(str(db))
    conn.executescript(SCHEMA_VIVO.read_text(encoding="utf-8"))
    conn.execute(PAPER_DDL)
    # Pesos/conclusoes pre-existentes (a migracao NAO pode toca-los).
    conn.execute("INSERT INTO agent_scores VALUES ('Hikari', 'lateral', 10, 5)")
    conn.execute("INSERT INTO stats_regime_hour VALUES"
                 " ('frxEURUSD', 'lateral', 10, 20, 12)")
    conn.execute(MEDIDOR_ACERTOS_DDL)
    conn.execute(
        "INSERT INTO medidor_acertos (par, hora, direcao, agente, acertos,"
        " erros, ev_total, ev_agregado, episodio_id, origem, created_at)"
        " VALUES ('frxEURUSD', 10, 'CALL', 'all', 3, 2, 1.5, 1.5,"
        " 'ep1', 'real', 1000)")

    def _sinal(symbol, epoch, direcao, payout, contract, profit, won,
               epoch_close, votos=()):
        cur = conn.execute(
            "INSERT INTO signals (symbol, epoch, regime, indicators, conta)"
            " VALUES (?, ?, ?, ?, ?)", (symbol, epoch, "teste", "{}", "DEMO"))
        signal_id = cur.lastrowid
        cur = conn.execute(
            "INSERT INTO decisions (signal_id, direction, payout,"
            " duration_s, approved, stake, reasons, conta)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (signal_id, direcao, payout, 300, 1, 1.0, "[]", "DEMO"))
        decision_id = cur.lastrowid
        conn.execute(
            "INSERT INTO orders (decision_id, contract_id, buy_price,"
            " epoch_open, duration_s, status) VALUES (?, ?, ?, ?, ?, ?)",
            (decision_id, contract, 1.0, epoch, 300,
             "won" if won else "lost"))
        conn.execute(
            "INSERT INTO journal (ts, kind, payload) VALUES (?, ?, ?)",
            (epoch_close * 1000, "result", json.dumps(
                {"contract_id": contract, "epoch_close": epoch_close,
                 "profit": profit, "won": won,
                 "status": "won" if won else "lost"})))
        for agente, aprova in votos:
            conn.execute(
                "INSERT INTO votes (signal_id, agent_name, approve,"
                " confidence, rationale, conta) VALUES (?, ?, ?, ?, ?, ?)",
                (signal_id, agente, aprova, 0.8, "teste", "DEMO"))

    def _paper(pid, symbol, direcao, payout, outcome, exit_ts):
        conn.execute(
            "INSERT INTO paper_positions (position_id, symbol, direction,"
            " payout, decided_ts, duration_s, status, exit_ts, outcome)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (pid, symbol, direcao, payout, exit_ts, 300, "resolved",
             exit_ts, outcome))

    _sinal("frxEURUSD", _epoch(2026, 12, 8, 10), "CALL", 1.95, 111,
           0.95, True, _epoch(2026, 12, 8, 10))          # T1 incluido
    _sinal("frxEURUSD", _epoch(2026, 12, 9, 5), "PUT", 1.95, 222,
           -1.0, False, _epoch(2026, 12, 9, 5))           # T2 corte (+parada)
    _sinal("frxGBPUSD", _epoch(2026, 12, 9, 4, 30), "CALL", 1.95, 333,
           0.80, True, _epoch(2026, 12, 9, 4, 30))        # T3 corte (=corte)
    _sinal("frxEURUSD", _epoch(2026, 12, 9, 4, 29), "CALL", 1.95, 444,
           0.95, True, _epoch(2026, 12, 9, 4, 29))        # T4 incluido
    _sinal("frxEURUSD", _epoch(2026, 12, 8, 13), "PUT", 1.95, 555,
           -1.0, False, _epoch(2026, 12, 8, 13))          # T5 parada
    _sinal("frxGBPUSD", _epoch(2026, 12, 8, 12), "CALL", 1.95, 666,
           0.80, True, _epoch(2026, 12, 8, 12))           # T6 parada (=ini)
    _sinal("frxEURUSD", _epoch(2026, 12, 8, 14), "CALL", 1.95, 777,
           0.95, True, _epoch(2026, 12, 8, 14))           # T7 incluido (=fim)
    _sinal("frxGBPUSD", _epoch(2026, 12, 8, 11), "PUT", 1.95, 888,
           -1.0, False, _epoch(2026, 12, 8, 11))          # T8 incluido
    _sinal("frxEURUSD", _epoch(2026, 12, 8, 21), "CALL", 1.95, 999,
           0.95, True, _epoch(2026, 12, 8, 21))           # T9 parada (aberto)
    _sinal("frxGBPUSD", _epoch(2026, 12, 8, 19), "CALL", 1.95, 1010,
           0.80, True, _epoch(2026, 12, 8, 19))           # T10 incluido
    _paper("p1", "frxGBPUSD", "CALL", 1.95, "win",
           _epoch(2026, 12, 7, 10))                        # P1 incluido
    _paper("p2", "frxEURUSD", "PUT", 1.85, "loss",
           _epoch(2026, 12, 9, 6))                         # P2 corte
    conn.commit()
    conn.close()

    linhas = [
        {"evento": "runner_commit_episodio", "episodio": 1,
         "ts": _epoch(2026, 12, 8, 9)},
        {"evento": "halt", "motivo": "teste", "ts": HALT_A_INICIO},
        {"evento": "runner_commit_episodio", "episodio": 2,
         "ts": HALT_A_FIM},
        {"evento": "halt", "motivo": "teste", "ts": HALT_B_INICIO},
        {"evento": "runner_commit_episodio", "episodio": 3,
         "ts": HALT_B_FIM},
        {"evento": "halt", "motivo": "teste", "ts": HALT_C_INICIO},
        {"evento": "runner_commit_episodio", "episodio": 4,
         "ts": HALT_C_FIM},
        {"evento": "stop", "sentinela": "STOP"},
        {"evento": "halt", "ts": "invalido"},
        "nao-json{",
    ]
    (work / "launcher-continuo.jsonl").write_text(
        "\n".join(json.dumps(l) if isinstance(l, dict) else l
                  for l in linhas) + "\n", encoding="utf-8")
    return base, db, work


def _importados(db):
    conn = sqlite3.connect(str(db))
    rows = conn.execute(
        "SELECT id, origem, fonte, incluido, motivo_exclusao, peso"
        " FROM historico_1_0_0 ORDER BY id").fetchall()
    conn.close()
    return {r[0]: {"origem": r[1], "fonte": r[2], "incluido": r[3],
                   "motivo": r[4], "peso": r[5]} for r in rows}


def _foto_pesos(db):
    """Conteudo das tabelas de pesos/conclusoes (nao podem mudar)."""
    conn = sqlite3.connect(str(db))
    foto = {}
    for tabela in ("agent_scores", "stats_regime_hour", "medidor_acertos"):
        try:
            foto[tabela] = sorted(conn.execute(
                "SELECT * FROM %s" % tabela).fetchall())
        except sqlite3.Error:
            foto[tabela] = None
    conn.close()
    return foto


def test_corte_epoch_e_constantes():
    assert mig.CORTE_09_12_0130_EPOCH == 1796790600
    assert mig.CORTE_09_12_0130_EPOCH == CORTE
    assert mig.PESO_LEGADO == 0.5
    assert mig.ORIGEM_LEGADO == "1.0.0"


def test_backup_antes_de_escrever(tmp_path):
    base, db, work = _db_com_trades(tmp_path)
    antes = mig.sha256_arquivo(db)
    rel = mig.migrar(db, work)
    backups = sorted((base / "data" / "backups").glob("historia-1-0-0-*"))
    assert len(backups) == 1
    copia = backups[0] / "omni.db"
    assert copia.is_file()
    assert mig.sha256_arquivo(copia) == antes
    assert rel["backup_sha256"]["omni.db"] == antes
    assert Path(rel["backup_dir"]) == backups[0]


def test_origem_1_0_0_e_fonte(tmp_path):
    base, db, work = _db_com_trades(tmp_path)
    mig.migrar(db, work)
    imp = _importados(db)
    assert len(imp) == 12
    for _id, row in imp.items():
        assert row["origem"] == "1.0.0"
    assert imp["ledger:111"]["fonte"] == "real"
    assert imp["paper:p1"]["fonte"] == "paper"


def test_exclui_corte_09_12(tmp_path):
    base, db, work = _db_com_trades(tmp_path)
    rel = mig.migrar(db, work)
    imp = _importados(db)
    assert rel["excluidas_corte"] == 3
    for _id in ("ledger:222", "ledger:333", "paper:p2"):
        assert imp[_id]["incluido"] == 0
        assert imp[_id]["motivo"] == mig.MOTIVO_CORTE
        assert imp[_id]["peso"] == 0.0
    # 1 min antes do corte entra.
    assert imp["ledger:444"]["incluido"] == 1


def test_exclui_periodo_parada(tmp_path):
    base, db, work = _db_com_trades(tmp_path)
    rel = mig.migrar(db, work)
    imp = _importados(db)
    assert rel["excluidas_parada"] == 3
    assert rel["paradas_n"] == 3
    assert rel["halts_encontrados"] == 3
    for _id in ("ledger:555", "ledger:666", "ledger:999"):
        assert imp[_id]["incluido"] == 0
        assert imp[_id]["motivo"] == mig.MOTIVO_PARADA
        assert imp[_id]["peso"] == 0.0
    # Fim do periodo (resume) e exclusivo: entra.
    assert imp["ledger:777"]["incluido"] == 1
    assert imp["ledger:888"]["incluido"] == 1
    assert imp["ledger:1010"]["incluido"] == 1


def test_precedencia_corte_antes_parada(tmp_path):
    # T2 esta >= corte E dentro do HALT B aberto: motivo e corte.
    base, db, work = _db_com_trades(tmp_path)
    mig.migrar(db, work)
    assert _importados(db)["ledger:222"]["motivo"] == mig.MOTIVO_CORTE


def test_halt_aberto(tmp_path):
    """Halt sem resume estende ao infinito: trade depois dele e parada."""
    base = tmp_path / "inst"
    work = base / "work"
    data = base / "data"
    work.mkdir(parents=True)
    data.mkdir(parents=True)
    db = data / "omni.db"
    conn = sqlite3.connect(str(db))
    conn.executescript(SCHEMA_VIVO.read_text(encoding="utf-8"))
    conn.execute(PAPER_DDL)
    epoch = _epoch(2026, 12, 8, 10)
    cur = conn.execute(
        "INSERT INTO signals (symbol, epoch, regime, indicators, conta)"
        " VALUES (?, ?, ?, ?, ?)", ("frxEURUSD", epoch, "teste", "{}", "DEMO"))
    sid = cur.lastrowid
    cur = conn.execute(
        "INSERT INTO decisions (signal_id, direction, payout, duration_s,"
        " approved, stake, reasons, conta) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (sid, "CALL", 1.95, 300, 1, 1.0, "[]", "DEMO"))
    did = cur.lastrowid
    conn.execute(
        "INSERT INTO orders (decision_id, contract_id, buy_price, epoch_open,"
        " duration_s, status) VALUES (?, ?, ?, ?, ?, ?)",
        (did, 42, 1.0, epoch, 300, "won"))
    conn.execute(
        "INSERT INTO journal (ts, kind, payload) VALUES (?, ?, ?)",
        (epoch * 1000, "result", json.dumps(
            {"contract_id": 42, "epoch_close": epoch, "profit": 0.95,
             "won": True, "status": "won"})))
    conn.commit()
    conn.close()
    halt_ts = _epoch(2026, 12, 8, 9)
    (work / "launcher-continuo.jsonl").write_text(
        json.dumps({"evento": "halt", "ts": halt_ts}) + "\n",
        encoding="utf-8")
    rel = mig.migrar(db, work)
    assert rel["paradas_n"] == 1
    assert rel["paradas"][0][1] is None  # fim aberto (tupla vira lista)
    imp = _importados(db)
    assert imp["ledger:42"]["incluido"] == 0
    assert imp["ledger:42"]["motivo"] == mig.MOTIVO_PARADA


def test_peso_legado(tmp_path):
    base, db, work = _db_com_trades(tmp_path)
    rel = mig.migrar(db, work)
    imp = _importados(db)
    assert rel["importadas"] == 6
    assert rel["peso_legado"] == 0.5
    for _id in ("ledger:111", "ledger:444", "ledger:777", "ledger:888",
                "ledger:1010", "paper:p1"):
        assert imp[_id]["incluido"] == 1
        assert imp[_id]["motivo"] is None
        assert imp[_id]["peso"] == 0.5


def test_nao_copia_pesos(tmp_path):
    base, db, work = _db_com_trades(tmp_path)
    antes = _foto_pesos(db)
    mig.migrar(db, work)
    assert _foto_pesos(db) == antes
    # O import nao tem coluna de peso/conclusao copiada: so o fator.
    conn = sqlite3.connect(str(db))
    cols = {r[1] for r in conn.execute(
        "PRAGMA table_info(historico_1_0_0)")}
    conn.close()
    assert "peso" in cols
    assert "agent_scores" not in cols and "conclusao" not in cols


def test_idempotente_e_forcar(tmp_path):
    base, db, work = _db_com_trades(tmp_path)
    rel1 = mig.migrar(db, work)
    with pytest.raises(mig.JaMigrada):
        mig.migrar(db, work)
    rel2 = mig.migrar(db, work, forcar=True)
    assert rel2["importadas"] == rel1["importadas"] == 6
    assert rel2["total_lidas"] == rel1["total_lidas"] == 12
    assert len(list((base / "data" / "backups").glob("historia-1-0-0-*"))) == 2
    assert len(_importados(db)) == 12


def test_jsonl_ausente(tmp_path):
    base, db, work = _db_com_trades(tmp_path)
    (work / "launcher-continuo.jsonl").unlink()
    rel = mig.migrar(db, work)
    assert rel["jsonl_ausente"] is True
    assert rel["paradas_indeterminadas"] is True
    assert rel["paradas_n"] == 0
    assert rel["excluidas_parada"] == 0
    # Sem paradas, so o corte exclui: 9 importadas.
    assert rel["importadas"] == 9
    assert rel["excluidas_corte"] == 3


def test_parada_manual_cli(tmp_path):
    base, db, work = _db_com_trades(tmp_path)
    # Parada manual 2026-12-08 10:00-12:00 UTC, contigua ao HALT A
    # (12:00-14:00): funde em [10:00, 14:00) + HALT B + HALT C = 3.
    ini = _epoch(2026, 12, 8, 10)
    fim = _epoch(2026, 12, 8, 12)
    rel = mig.migrar(db, work, paradas_extras=[(ini, fim)])
    imp = _importados(db)
    # T8 (11:00) e T1 (10:00, inicio inclusivo) caem na parada manual.
    assert imp["ledger:888"]["incluido"] == 0
    assert imp["ledger:888"]["motivo"] == mig.MOTIVO_PARADA
    assert imp["ledger:111"]["incluido"] == 0
    assert rel["paradas_n"] == 3
    assert rel["importadas"] == 4
    assert rel["excluidas_parada"] == 5


def test_relatorio(tmp_path):
    base, db, work = _db_com_trades(tmp_path)
    rel = mig.migrar(db, work)
    assert rel["status"] == "concluida"
    assert rel["total_lidas"] == 12
    assert rel["importadas"] == 6
    assert rel["excluidas_corte"] == 3
    assert rel["excluidas_parada"] == 3
    assert rel["ignoradas"] == 0
    assert rel["corte_epoch"] == 1796790600
    assert rel["stops_sem_ts"] == 1
    assert (work / "migracao-historia-1-1-0.json").is_file()
    salvo = json.loads(
        (work / "migracao-historia-1-1-0.json").read_text(encoding="utf-8"))
    assert salvo["status"] == "concluida"
    assert salvo["importadas"] == 6


def test_db_ausente(tmp_path):
    base, db, work = _db_com_trades(tmp_path)
    with pytest.raises(mig.MigracaoErro):
        mig.migrar(base / "data" / "nao-existe.db", work)


def test_banco_travado(tmp_path):
    base, db, work = _db_com_trades(tmp_path)
    trava = sqlite3.connect(str(db))
    trava.execute("BEGIN EXCLUSIVE")
    try:
        with pytest.raises(mig.MigracaoErro):
            mig.migrar(db, work, busy_timeout_ms=100)
    finally:
        trava.rollback()
        trava.close()
    # Nada foi importado (rollback); backup ja existia, inofensivo.
    conn = sqlite3.connect(str(db))
    tabelas = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    conn.close()
    assert "historico_1_0_0" not in tabelas


def test_ler_periodos_parada_fusao():
    periodos, info = mig.ler_periodos_parada(None, [(100, 200), (150, 300)])
    assert periodos == [(100, 300)]
    assert info["jsonl_ausente"] is True
    periodos, _info = mig.ler_periodos_parada(
        None, [(100, 200), (300, None)])
    assert periodos == [(100, 200), (300, None)]
    assert mig.em_parada(150, periodos) is True
    assert mig.em_parada(200, periodos) is False
    assert mig.em_parada(500, periodos) is True
    assert mig.em_parada(250, periodos) is False
