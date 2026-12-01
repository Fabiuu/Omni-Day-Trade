"""update1 (A5, dono): montar_status publica a chave aditiva
'acerto_direcional' (medidor read-only de scripts/acerto_direcional.py)
quando recebe db_path; None quando nao recebe (instalado antigo) ou a
leitura falha. Cache de 60 s como _desempenho_cache.
"""
import sqlite3

from engine.application import forex_demo_relay as relay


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
    conn.execute("INSERT INTO signals (symbol, epoch)"
                 " VALUES ('frxEURUSD', 900)")
    conn.execute("INSERT INTO decisions (signal_id, direction, payout,"
                 " duration_s, approved, stake, reasons, conta)"
                 " VALUES (1, 'CALL', 0.87, 900, 1, 0,"
                 " 'panel_db_no_order', 'DEMO')")
    for ep, close in ((840, 1.10), (1740, 1.12)):
        conn.execute('INSERT INTO candles VALUES (?, 60, ?, ?)',
                     ('frxEURUSD', ep, close))
    conn.commit()
    conn.close()


def test_status_com_db_publica_acerto(tmp_path):
    relay._ACERTO_CACHE.clear()
    db = tmp_path / 'run.sqlite'
    _db(db)
    st = relay.montar_status(tmp_path, utc=lambda: 1795411200.0,
                             db_path=str(db))
    bloco = st['acerto_direcional']
    assert bloco['total']['n'] == 1 and bloco['total']['acertos'] == 1
    assert 'nao prova vantagem' in bloco['aviso']


def test_status_sem_db_acerto_none(tmp_path):
    relay._ACERTO_CACHE.clear()
    st = relay.montar_status(tmp_path, utc=lambda: 1795411200.0)
    assert st['acerto_direcional'] is None


def test_status_db_ruim_acerto_none_sem_derrubar(tmp_path):
    relay._ACERTO_CACHE.clear()
    st = relay.montar_status(tmp_path, utc=lambda: 1795411200.0,
                             db_path=str(tmp_path / 'nao.sqlite'))
    assert st['acerto_direcional'] is None
    assert st['ts_epoch'] == 1795411200  # status segue montado


def test_cache_60s_evita_releitura(tmp_path, monkeypatch):
    relay._ACERTO_CACHE.clear()
    db = tmp_path / 'run.sqlite'
    _db(db)
    chamadas = []
    import scripts.acerto_direcional as med
    orig = med.carrega_sinais
    monkeypatch.setattr(med, 'carrega_sinais',
                        lambda c: (chamadas.append(1), orig(c))[1])
    relay._acerto_cache(str(db), 1000)
    relay._acerto_cache(str(db), 1030)   # dentro da janela: cache
    relay._acerto_cache(str(db), 1061)   # fora da janela: rele
    assert len(chamadas) == 2
