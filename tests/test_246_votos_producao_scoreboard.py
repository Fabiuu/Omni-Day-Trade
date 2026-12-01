"""Contrato escritor->leitor dos votos por agente (frente A item 1, Refs #59/#62).

Prova que votos gravados no formato EXATO do escritor de producao
(_persist_decision em scripts/aceite_1_live_demo.py: INSERT INTO votes
(signal_id,agent_name,approve,confidence,rationale,conta) com conta='DEMO')
sao lidos por Scoreboard.accuracy_stats_window. Guarda contra drift de
schema/consulta entre escritor e leitor: o cenario que deixou o PC rodando
com pesos 0,5-2,0 sem nenhum voto gravado (build antigo sem o escritor).
"""
import time

from engine.agents.scoreboard import Scoreboard
from engine.models import Regime
from engine.storage.db import connect, log_journal


def _cadeia_resolvida(conn):
    """signal -> decision -> order won + resultado no journal (sem voto)."""
    conn.execute(
        "INSERT INTO signals (symbol, epoch, regime, indicators) VALUES (?,?,?,?)",
        ("R_100", 1000, "trend", "{}"))
    signal_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.execute(
        "INSERT INTO decisions (signal_id, direction, payout, duration_s, approved, stake, reasons)"
        " VALUES (?,?,?,?,?,?,?)",
        (signal_id, "CALL", .9, 900, 1, 0, "[]"))
    decision_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.execute(
        "INSERT INTO orders (decision_id, contract_id, buy_price, epoch_open, duration_s, status)"
        " VALUES (?,?,?,?,?,?)",
        (decision_id, 424242, 1, 1000, 900, "won"))
    log_journal(conn, "result", {"contract_id": 424242, "won": True,
                            "epoch_close": int(time.time()) - 60})
    return signal_id


def _voto_formato_producao(conn, signal_id):
    # INSERT identico ao de _persist_decision (scripts/aceite_1_live_demo.py).
    conn.execute(
        "INSERT INTO votes(signal_id,agent_name,approve,confidence,"
        "rationale,conta) VALUES(?,?,?,?,?,'DEMO')",
        (signal_id, "especialista:tendencia", 1, 0.8, "prova contrato"))


def test_scoreboard_le_voto_no_formato_do_escritor_de_producao(tmp_path):
    conn = connect(str(tmp_path / "db.sqlite"))
    signal_id = _cadeia_resolvida(conn)
    _voto_formato_producao(conn, signal_id)
    conn.commit()
    count, correct, acc = Scoreboard(conn).accuracy_stats_window(
        "especialista:tendencia", Regime.TREND, 30)
    assert (count, correct) == (1, 1)
    assert acc == 1.0


def test_sem_voto_gravado_scoreboard_nao_ve_nada(tmp_path):
    # Cenario do PC antes do update: cadeia resolvida existe, mas nenhum voto
    # foi gravado -> acuracia tem que ser zero, nunca inventada.
    conn = connect(str(tmp_path / "db.sqlite"))
    _cadeia_resolvida(conn)
    conn.commit()
    count, correct, acc = Scoreboard(conn).accuracy_stats_window(
        "especialista:tendencia", Regime.TREND, 30)
    assert (count, correct, acc) == (0, 0, 0.0)
