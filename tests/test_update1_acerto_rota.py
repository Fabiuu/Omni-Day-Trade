"""update1 (A5, dono): rota SOMENTE-LEITURA /continuo/acerto-direcional
expoe o medidor de acerto direcional (scripts/acerto_direcional.py,
pacote7) no painel do PC. Reutiliza as funcoes do script (C5: nada
movido/duplicado), sqlite mode=ro, AVISO em toda resposta.
"""
import sqlite3

from fastapi.testclient import TestClient

from engine.api.continuo_readonly import create_app


def _db(path):
    conn = sqlite3.connect(str(path))
    conn.execute('CREATE TABLE signals (id INTEGER PRIMARY KEY'
                 ' AUTOINCREMENT, symbol TEXT NOT NULL,'
                 ' epoch INTEGER NOT NULL)')
    conn.execute('CREATE TABLE decisions (id INTEGER PRIMARY KEY'
                 ' AUTOINCREMENT, signal_id INTEGER NOT NULL,'
                 ' direction TEXT NOT NULL, payout REAL NOT NULL,'
                 ' duration_s INTEGER NOT NULL, approved INTEGER NOT NULL,'
                 ' stake REAL NOT NULL, reasons TEXT NOT NULL,'
                 ' conta TEXT NOT NULL)')
    conn.execute('CREATE TABLE candles (symbol TEXT NOT NULL,'
                 ' granularity_s INTEGER NOT NULL, epoch INTEGER NOT NULL,'
                 ' close REAL NOT NULL)')
    # sinal 1: CALL na borda 900; entrada 1.10 (close do M1 840),
    # expiracao 1.12 (close do M1 1740) -> acerto.
    conn.execute("INSERT INTO signals (symbol, epoch)"
                 " VALUES ('frxEURUSD', 900)")
    conn.execute("INSERT INTO decisions (signal_id, direction, payout,"
                 " duration_s, approved, stake, reasons, conta)"
                 " VALUES (1, 'CALL', 0.87, 900, 1, 0,"
                 " 'panel_db_no_order', 'DEMO')")
    # sinal 2: PUT na borda 1800; entrada 1.12, expiracao 1.12 -> nulo.
    conn.execute("INSERT INTO signals (symbol, epoch)"
                 " VALUES ('frxEURUSD', 1800)")
    conn.execute("INSERT INTO decisions (signal_id, direction, payout,"
                 " duration_s, approved, stake, reasons, conta)"
                 " VALUES (2, 'PUT', 0.87, 900, 1, 0,"
                 " 'panel_db_no_order', 'DEMO')")
    for ep, close in ((840, 1.10), (1740, 1.12), (2640, 1.12)):
        conn.execute('INSERT INTO candles VALUES (?, 60, ?, ?)',
                     ('frxEURUSD', ep, close))
    # sinal 3: com ordem REAL de stake -> NAO entra no medidor.
    conn.execute("INSERT INTO signals (symbol, epoch)"
                 " VALUES ('frxEURUSD', 2700)")
    conn.execute("INSERT INTO decisions (signal_id, direction, payout,"
                 " duration_s, approved, stake, reasons, conta)"
                 " VALUES (3, 'CALL', 0.87, 900, 1, 1, 'buy_ok', 'DEMO')")
    conn.commit()
    conn.close()


def test_rota_acerto_direcional_ok(tmp_path):
    db = tmp_path / 'run.sqlite'
    _db(db)
    (tmp_path / 'cycle-log.jsonl').write_text(
        '{"gate_reason": "panel_db_no_order"}\n', encoding='utf-8')
    cli = TestClient(create_app(database_path=str(db),
                                host_root=str(tmp_path)))
    r = cli.get('/continuo/acerto-direcional')
    assert r.status_code == 200
    corpo = r.json()
    assert corpo['total']['sinais'] == 2  # o com stake nao entra
    assert corpo['total']['n'] == 1       # empate fora de n
    assert corpo['total']['acertos'] == 1
    assert 'nao prova vantagem' in corpo['aviso']
    assert corpo['cycle_log'] is not None


def test_rota_sem_cycle_log_retorna_none(tmp_path):
    db = tmp_path / 'run.sqlite'
    _db(db)
    cli = TestClient(create_app(database_path=str(db),
                                host_root=str(tmp_path)))
    r = cli.get('/continuo/acerto-direcional')
    assert r.status_code == 200
    assert r.json()['cycle_log'] is None


def test_rota_db_ausente_falha_fechado(tmp_path):
    cli = TestClient(create_app(database_path=str(tmp_path / 'nao.sqlite'),
                                host_root=str(tmp_path)))
    assert cli.get('/continuo/acerto-direcional').status_code == 503
