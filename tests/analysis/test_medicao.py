"""Testes da medicao por par, hora, direcao e agente (item 2).

Fixture nasce do schema vivo (tests/fixtures/omni_live_schema.sql):
se a medicao ler coluna/tabela que nao existe no banco vivo, o
teste quebra na hora (drift = falha alta). Operacoes gravadas com
valores calculados a mao; cada balde tem o valor exato esperado.
"""
import json
import os
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from analysis import medicao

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


def _db_com_operacoes(tmp_path):
    """DB fake com 3 operacoes ledger + 2 paper, valores conhecidos.

    Ledger (journal kind='result', ligadas por contract_id):
    - 111 frxEURUSD CALL 09h win +0.95 (Hikari aprova, Yami aprova,
      Raiden rejeita)
    - 222 frxEURUSD PUT  10h loss -1.00 (Hikari aprova, Yami rejeita)
    - 333 frxGBPUSD CALL 09h win +0.80 (Yami aprova)
    Paper (sem agente):
    - p1 frxEURUSD CALL payout 1.95 win 12h -> +0.95
    - p2 frxGBPUSD PUT  payout 1.85 loss 12h -> -1.00
    Totais: 5 ops, 3 wins, profit +0.70, win_rate 0.60, ev 0.14.
    """
    db = tmp_path / "test.db"
    conn = sqlite3.connect(str(db))
    conn.executescript(SCHEMA_VIVO.read_text(encoding="utf-8"))
    conn.execute(PAPER_DDL)

    def _sinal(symbol, epoch, direcao, payout, contract, status,
               profit, won, epoch_close, votos):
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
            (decision_id, contract, 1.0, epoch, 300, status))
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

    _sinal("frxEURUSD", _epoch(2023, 11, 14, 9), "CALL", 1.95, 111,
           "won", 0.95, True, _epoch(2023, 11, 14, 9, 15),
           [("Hikari", 1), ("Yami", 1), ("Raiden", 0)])
    _sinal("frxEURUSD", _epoch(2023, 11, 14, 10), "PUT", 1.90, 222,
           "lost", -1.0, False, _epoch(2023, 11, 14, 10, 15),
           [("Hikari", 1), ("Yami", 0)])
    _sinal("frxGBPUSD", _epoch(2023, 11, 14, 9), "CALL", 1.80, 333,
           "won", 0.80, True, _epoch(2023, 11, 14, 9, 15),
           [("Yami", 1)])
    for pid, symbol, direcao, payout, outcome, exit_ts in [
            ("p1", "frxEURUSD", "CALL", 1.95, "win", _epoch(2023, 11, 14, 12)),
            ("p2", "frxGBPUSD", "PUT", 1.85, "loss", _epoch(2023, 11, 14, 12, 30))]:
        conn.execute(
            "INSERT INTO paper_positions (position_id, symbol, direction,"
            " payout, decided_ts, duration_s, status, exit_ts, outcome)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (pid, symbol, direcao, payout, exit_ts, 300, "resolved",
             exit_ts, outcome))
    conn.commit()
    conn.close()
    return db


def test_cortes_exatos(tmp_path):
    """Os 4 cortes com os valores calculados a mao."""
    rel = medicao.gerar_relatorio(str(_db_com_operacoes(tmp_path)))
    r = rel["resumo"]
    assert r["operacoes"] == 5
    assert r["wins"] == 3
    assert r["losses"] == 2
    assert r["win_rate"] == pytest.approx(0.6)
    assert r["profit_total"] == pytest.approx(0.70)
    assert r["ev"] == pytest.approx(0.14)
    assert r["origens"] == {"real": 3, "paper": 2}
    assert r["ignoradas"] == 0
    assert r["sem_agente"] == 2

    eur = rel["por_par"]["frxEURUSD"]
    assert (eur["n"], eur["wins"], eur["losses"]) == (3, 2, 1)
    assert eur["profit_total"] == pytest.approx(0.90)
    assert eur["win_rate"] == pytest.approx(2 / 3)
    assert eur["ev"] == pytest.approx(0.30)
    gbp = rel["por_par"]["frxGBPUSD"]
    assert (gbp["n"], gbp["wins"], gbp["losses"]) == (2, 1, 1)
    assert gbp["profit_total"] == pytest.approx(-0.20)
    assert gbp["ev"] == pytest.approx(-0.10)

    h09 = rel["por_hora"]["09"]
    assert (h09["n"], h09["wins"]) == (2, 2)
    assert h09["profit_total"] == pytest.approx(1.75)
    h10 = rel["por_hora"]["10"]
    assert (h10["n"], h10["losses"]) == (1, 1)
    assert h10["profit_total"] == pytest.approx(-1.0)
    h12 = rel["por_hora"]["12"]
    assert (h12["n"], h12["wins"], h12["losses"]) == (2, 1, 1)
    assert h12["profit_total"] == pytest.approx(-0.05)

    call = rel["por_direcao"]["CALL"]
    assert (call["n"], call["wins"]) == (3, 3)
    assert call["profit_total"] == pytest.approx(2.70)
    put = rel["por_direcao"]["PUT"]
    assert (put["n"], put["losses"]) == (2, 2)
    assert put["profit_total"] == pytest.approx(-2.0)

    hikari = rel["por_agente"]["Hikari"]
    assert (hikari["n"], hikari["wins"], hikari["losses"]) == (2, 1, 1)
    assert hikari["profit_total"] == pytest.approx(-0.05)
    yami = rel["por_agente"]["Yami"]
    assert (yami["n"], yami["wins"]) == (2, 2)
    assert yami["profit_total"] == pytest.approx(1.75)
    assert "Raiden" not in rel["por_agente"]


def test_agente_rejeitou_nao_atribuido(tmp_path):
    """Voto approve=0 nao atribui a operacao ao agente."""
    rel = medicao.gerar_relatorio(str(_db_com_operacoes(tmp_path)))
    assert "Raiden" not in rel["por_agente"]
    # Yami rejeitou a 222: nao conta a loss dele.
    assert rel["por_agente"]["Yami"]["losses"] == 0


def test_paper_sem_atribuicao_por_agente(tmp_path):
    """Paper nao entra no corte por agente (sem ligacao com signal)."""
    rel = medicao.gerar_relatorio(str(_db_com_operacoes(tmp_path)))
    total_agente = sum(b["n"] for b in rel["por_agente"].values())
    assert total_agente == 4  # 111 p/ 2 agentes + 222 + 333
    assert rel["resumo"]["operacoes"] == 5


def test_db_inexistente():
    """DB inexistente e fail-closed (nao relatorio vazio)."""
    with pytest.raises(ValueError, match="database_required"):
        medicao.gerar_relatorio("/caminho/inexistente.db")


def test_db_vazio(tmp_path):
    """DB existente sem operacoes: relatorio vazio valido, zeros."""
    db = tmp_path / "vazio.db"
    conn = sqlite3.connect(str(db))
    conn.executescript(SCHEMA_VIVO.read_text(encoding="utf-8"))
    conn.commit()
    conn.close()
    rel = medicao.gerar_relatorio(str(db))
    assert rel["resumo"]["operacoes"] == 0
    assert rel["resumo"]["win_rate"] == 0.0
    assert rel["resumo"]["ev"] == 0.0
    assert rel["por_par"] == {}
    assert rel["por_hora"] == {}
    assert rel["por_direcao"] == {}
    assert rel["por_agente"] == {}


def test_determinismo(tmp_path):
    """Mesma entrada => mesma saida byte a byte."""
    db = str(_db_com_operacoes(tmp_path))
    a = json.dumps(medicao.gerar_relatorio(db), sort_keys=True)
    b = json.dumps(medicao.gerar_relatorio(db), sort_keys=True)
    assert a == b


def test_hora_e_utc(tmp_path, monkeypatch):
    """Hora do corte e UTC, nao local (mata mutante de tz local)."""
    if not hasattr(time, "tzset"):
        pytest.skip("tzset indisponivel (Windows)")
    monkeypatch.setenv("TZ", "America/Sao_Paulo")
    time.tzset()
    try:
        rel = medicao.gerar_relatorio(str(_db_com_operacoes(tmp_path)))
    finally:
        monkeypatch.delenv("TZ", raising=False)
        time.tzset()
    assert "09" in rel["por_hora"]  # 09h UTC = 06h em Sao Paulo
    assert "06" not in rel["por_hora"]


def test_sem_tabela_paper(tmp_path):
    """Banco sem paper_positions: so ledger, sem erro."""
    db = tmp_path / "sem_paper.db"
    conn = sqlite3.connect(str(db))
    conn.executescript(SCHEMA_VIVO.read_text(encoding="utf-8"))
    epoch = _epoch(2023, 11, 14, 9)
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
        "INSERT INTO orders (decision_id, contract_id, buy_price,"
        " epoch_open, duration_s, status) VALUES (?, ?, ?, ?, ?, ?)",
        (did, 999, 1.0, epoch, 300, "won"))
    conn.execute(
        "INSERT INTO journal (ts, kind, payload) VALUES (?, ?, ?)",
        (epoch * 1000, "result", json.dumps(
            {"contract_id": 999, "epoch_close": epoch, "profit": 0.95,
             "won": True, "status": "won"})))
    conn.commit()
    conn.close()
    rel = medicao.gerar_relatorio(str(db))
    assert rel["resumo"]["operacoes"] == 1
    assert rel["resumo"]["origens"] == {"real": 1, "paper": 0}


def test_result_invalido_ignorado(tmp_path):
    """Linhas 'result' invalidas sao ignoradas e contadas."""
    db = _db_com_operacoes(tmp_path)
    conn = sqlite3.connect(str(db))
    base = _epoch(2023, 11, 14, 13)
    # profit nao numerico
    conn.execute(
        "INSERT INTO journal (ts, kind, payload) VALUES (?, ?, ?)",
        (base * 1000, "result", json.dumps(
            {"contract_id": 777, "epoch_close": base, "profit": "abc",
             "won": True, "status": "won"})))
    # sem contract_id
    conn.execute(
        "INSERT INTO journal (ts, kind, payload) VALUES (?, ?, ?)",
        (base * 1000, "result", json.dumps(
            {"epoch_close": base, "profit": 1.0, "won": True,
             "status": "won"})))
    # contract_id sem ordem correspondente (nao aparece no JOIN)
    conn.execute(
        "INSERT INTO journal (ts, kind, payload) VALUES (?, ?, ?)",
        (base * 1000, "result", json.dumps(
            {"contract_id": 888, "epoch_close": base, "profit": 1.0,
             "won": True, "status": "won"})))
    # replay: mesmo contract_id da 111 (duplicata)
    conn.execute(
        "INSERT INTO journal (ts, kind, payload) VALUES (?, ?, ?)",
        (base * 1000, "result", json.dumps(
            {"contract_id": 111, "epoch_close": base, "profit": 0.95,
             "won": True, "status": "won"})))
    conn.commit()
    conn.close()
    rel = medicao.gerar_relatorio(str(db))
    assert rel["resumo"]["operacoes"] == 5  # nada a mais contou
    # abc + sem id + sem ordem + duplicata
    assert rel["resumo"]["ignoradas"] == 4


def test_symlink_recusado(tmp_path):
    """Symlink para o banco e recusado (fail-closed)."""
    db = _db_com_operacoes(tmp_path)
    link = tmp_path / "link.db"
    try:
        os.symlink(db, link)
    except OSError:
        pytest.skip("symlink indisponivel")
    with pytest.raises(ValueError, match="symlink_forbidden"):
        medicao.gerar_relatorio(str(link))


def test_cli(tmp_path):
    """CLI escreve relatorio.json + relatorio.md; JSON bate o computo."""
    db = _db_com_operacoes(tmp_path)
    saida = tmp_path / "saida"
    rc = medicao.main(["--db", str(db), "--saida", str(saida)])
    assert rc == 0
    rel_json = json.loads((saida / "relatorio.json").read_text(encoding="utf-8"))
    assert rel_json == medicao.gerar_relatorio(str(db))
    md = (saida / "relatorio.md").read_text(encoding="utf-8")
    assert "Por par" in md and "Por agente" in md
    assert "frxEURUSD" in md and "Hikari" in md
    assert medicao.main(["--db", str(tmp_path / "falta.db"),
                         "--saida", str(saida)]) == 1


def _intent_settled(conn, symbol, direcao, contract, profit, epoch,
                    votos=()):
    cur = conn.execute(
        "INSERT INTO signals (symbol, epoch, regime, indicators, conta)"
        " VALUES (?, ?, ?, ?, ?)", (symbol, epoch, "teste", "{}", "DEMO"))
    signal_id = cur.lastrowid
    cur = conn.execute(
        "INSERT INTO decisions (signal_id, direction, payout, duration_s,"
        " approved, stake, reasons, conta) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (signal_id, direcao, 1.9, 300, 1, 1.0, "[]", "DEMO"))
    decision_id = cur.lastrowid
    conn.execute(
        "INSERT INTO order_intents (idempotency_key, scope, decision_id,"
        " proposal_id, ask_price, created_ms, state, contract_id,"
        " settle_profit, settle_status, settle_epoch)"
        " VALUES (?, ?, ?, ?, ?, ?, 'settled', ?, ?, ?, ?)",
        ("k-%s" % contract, "DEMO", decision_id, "p-%s" % contract, 1.0,
         epoch * 1000, contract, str(profit),
         "won" if profit > 0 else "lost", epoch))
    for agente, aprova in votos:
        conn.execute(
            "INSERT INTO votes (signal_id, agent_name, approve, confidence,"
            " rationale, conta) VALUES (?, ?, ?, ?, ?, ?)",
            (signal_id, agente, aprova, 0.8, "teste", "DEMO"))
    return decision_id


def test_intents_settled_sem_journal(tmp_path):
    """Item 2: longa grava em order_intents, journal/orders vazios.

    O export nao pode sair vazio: settled vira operacao com par, hora
    UTC, direcao e agente; resolved_no_buy nao conta.
    """
    db = tmp_path / "intents.db"
    conn = sqlite3.connect(str(db))
    conn.executescript(SCHEMA_VIVO.read_text(encoding="utf-8"))
    _intent_settled(conn, "frxEURUSD", "CALL", 1001, 0.80,
                    _epoch(2023, 11, 14, 9, 15), votos=[("Hikari", 1)])
    _intent_settled(conn, "frxEURUSD", "PUT", 1002, -1.0,
                    _epoch(2023, 11, 14, 10, 15))
    did = _intent_settled(conn, "frxGBPUSD", "CALL", 1003, 0.90,
                          _epoch(2023, 11, 14, 10, 20))
    conn.execute(
        "UPDATE order_intents SET state='resolved_no_buy',"
        " contract_id=NULL, settle_profit=NULL, settle_epoch=NULL"
        " WHERE decision_id=?", (did,))
    conn.commit()
    conn.close()
    rel = medicao.gerar_relatorio(str(db))
    r = rel["resumo"]
    assert (r["operacoes"], r["wins"], r["losses"]) == (2, 1, 1)
    assert r["profit_total"] == pytest.approx(-0.20)
    assert r["origens"] == {"real": 2, "paper": 0}
    assert r["ignoradas"] == 0 and r["sem_agente"] == 1
    assert rel["por_par"]["frxEURUSD"]["n"] == 2
    assert rel["por_hora"]["09"]["wins"] == 1
    assert rel["por_direcao"]["PUT"]["losses"] == 1
    assert rel["por_agente"]["Hikari"]["n"] == 1


def test_intent_e_journal_mesmo_contrato_nao_duplica(tmp_path):
    """Contrato presente nas duas fontes conta uma vez, sem ignorada."""
    db = _db_com_operacoes(tmp_path)
    conn = sqlite3.connect(str(db))
    did = conn.execute(
        "SELECT decision_id FROM orders WHERE contract_id=111").fetchone()[0]
    conn.execute(
        "INSERT INTO order_intents (idempotency_key, scope, decision_id,"
        " proposal_id, ask_price, created_ms, state, contract_id,"
        " settle_profit, settle_status, settle_epoch)"
        " VALUES ('k-111', 'DEMO', ?, 'p-111', 1.0, ?, 'settled', 111,"
        " '0.95', 'won', ?)",
        (did, _epoch(2023, 11, 14, 9) * 1000, _epoch(2023, 11, 14, 9, 15)))
    conn.commit()
    conn.close()
    rel = medicao.gerar_relatorio(str(db))
    assert rel["resumo"]["operacoes"] == 5
    assert rel["resumo"]["ignoradas"] == 0


def test_intent_settled_invalida_ignorada_e_contada(tmp_path):
    """Settled com lucro ilegivel nao vira operacao; conta ignorada."""
    db = tmp_path / "intent-invalida.db"
    conn = sqlite3.connect(str(db))
    conn.executescript(SCHEMA_VIVO.read_text(encoding="utf-8"))
    _intent_settled(conn, "frxEURUSD", "CALL", 2001, 0.80,
                    _epoch(2023, 11, 14, 9, 15))
    conn.execute(
        "UPDATE order_intents SET settle_profit='abc' WHERE contract_id=2001")
    conn.commit()
    conn.close()
    rel = medicao.gerar_relatorio(str(db))
    assert rel["resumo"]["operacoes"] == 0
    assert rel["resumo"]["ignoradas"] == 1
