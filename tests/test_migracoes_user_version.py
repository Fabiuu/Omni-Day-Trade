"""Migracao por PRAGMA user_version (#96): sem perda, idempotente, fail-closed, backup+transacao.

Base de prova: CÓPIA do schema real do omni.db da PC (tests/fixtures/omni_live_schema.sql),
populada com dados. Nada aqui toca o omni.db da PC.
"""
import shutil
import sqlite3
from pathlib import Path

import pytest

from engine.storage import migracoes
from engine.storage.db import connect
from engine.storage.migracoes import MigracaoErro, aplica_migracoes, versao_atual

SCHEMA_VIVO = Path(__file__).parent / 'fixtures' / 'omni_live_schema.sql'
NOVAS_TABELAS_OK = {'medidor_acertos'}


def _banco_vivo_com_dados(path):
    conn = sqlite3.connect(str(path))
    conn.executescript(SCHEMA_VIVO.read_text(encoding='utf-8'))
    for i in range(1, 6):
        conn.execute('INSERT INTO signals (symbol, epoch, regime, indicators, conta) VALUES (?,?,?,?,?)',
                     (f'frxPAR{i}', 1700000000 + i, 'r', '{"a":%d}' % i, 'DEMO' if i % 2 else 'REAL'))
        conn.execute('INSERT INTO decisions (signal_id, direction, payout, duration_s, approved, stake, reasons, conta)'
                     ' VALUES (?,?,?,?,?,?,?,?)', (i, 'CALL', 0.95, 300, 1, 1.0 * i, '[]', 'DEMO'))
        conn.execute('INSERT INTO votes (signal_id, agent_name, approve, confidence, rationale, conta)'
                     ' VALUES (?,?,?,?,?,?)', (i, f'ag{i}', 1, 0.5, 'ok', 'DEMO'))
        conn.execute('INSERT INTO journal (ts, kind, payload) VALUES (?,?,?)', (1700000000000 + i, 'signal', '{}'))
        conn.execute('INSERT INTO ticks (symbol, epoch, quote, pip_size, received_ms) VALUES (?,?,?,?,?)',
                     ('frxEURUSD', 1700000000 + i, 1.1 + i / 1000, 0.0001, 1700000000000 + i))
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('running','1')")
    conn.execute("INSERT OR REPLACE INTO engine_state (key, value) VALUES ('cut_epoch_signal_id','0')")
    conn.commit()
    conn.close()


def _snapshot(path):
    """{tabela: (colunas, linhas)} + nomes de objetos do schema, lendo o arquivo."""
    conn = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    try:
        objetos = {(t, n) for t, n in conn.execute(
            "SELECT type, name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'")}
        tabelas = {}
        for (nome,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall():
            cols = [r[1] for r in conn.execute(f'PRAGMA table_info({nome})')]
            linhas = sorted((tuple(r) for r in conn.execute(f'SELECT * FROM {nome}')), key=repr) if cols else []
            tabelas[nome] = (cols, linhas)
        return objetos, tabelas
    finally:
        conn.close()


def _uv(path):
    c = sqlite3.connect(str(path))
    try:
        return c.execute('PRAGMA user_version').fetchone()[0]
    finally:
        c.close()


def test_migracao_na_copia_do_schema_vivo_nao_perde_nada(tmp_path):
    db = tmp_path / 'omni.db'
    _banco_vivo_com_dados(db)
    assert _uv(db) == 0  # como o omni.db da PC hoje
    antes_obj, antes_tab = _snapshot(db)
    assert sum(len(v[1]) for v in antes_tab.values()) > 20  # nao e vacuo

    connect(str(db)).close()

    depois_obj, depois_tab = _snapshot(db)
    assert _uv(db) == versao_atual() == 1
    # nenhum objeto (tabela/indice/trigger) some; so o permitido aparece
    assert antes_obj <= depois_obj
    assert {n for t, n in depois_obj - antes_obj if t == 'table'} <= NOVAS_TABELAS_OK
    for nome, (cols, linhas) in antes_tab.items():
        dcols, dlinhas = depois_tab[nome]
        assert dcols[:len(cols)] == cols or set(cols) <= set(dcols), nome  # nenhuma coluna some
        assert dlinhas == linhas, nome  # conteudo identico, linha a linha


def test_banco_legado_sem_coluna_conta_sobe_sem_perder_linhas(tmp_path):
    db = tmp_path / 'legado.db'
    conn = sqlite3.connect(str(db))
    conn.executescript(SCHEMA_VIVO.read_text(encoding='utf-8'))
    # simula banco ANTES da v22n: recria signals/votes/decisions sem conta
    conn.executescript('''
        DROP TABLE votes; DROP TABLE decisions; DROP TABLE signals;
        CREATE TABLE signals (id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT NOT NULL, epoch INTEGER NOT NULL,
            regime TEXT NOT NULL, indicators TEXT NOT NULL);
        CREATE TABLE decisions (id INTEGER PRIMARY KEY AUTOINCREMENT, signal_id INTEGER NOT NULL, direction TEXT NOT NULL,
            payout REAL NOT NULL, duration_s INTEGER NOT NULL, approved INTEGER NOT NULL, stake REAL NOT NULL, reasons TEXT NOT NULL);
        CREATE TABLE votes (id INTEGER PRIMARY KEY AUTOINCREMENT, signal_id INTEGER NOT NULL, agent_name TEXT NOT NULL,
            approve INTEGER NOT NULL, confidence REAL NOT NULL, rationale TEXT NOT NULL);
        INSERT INTO signals (symbol, epoch, regime, indicators) VALUES ('frxEURUSD', 1, 'r', '{}'), ('frxGBPUSD', 2, 'r', '{}');
        INSERT INTO decisions (signal_id, direction, payout, duration_s, approved, stake, reasons) VALUES (1,'CALL',0.9,300,1,1.0,'[]');
        INSERT INTO votes (signal_id, agent_name, approve, confidence, rationale) VALUES (1,'a',1,0.5,'x');
    ''')
    conn.commit(); conn.close()
    antes = _snapshot(db)[1]
    connect(str(db)).close()
    depois = _snapshot(db)[1]
    for t in ('signals', 'decisions', 'votes'):
        assert 'conta' in depois[t][0]
        assert [l[:-1] for l in depois[t][1]] == antes[t][1]  # linhas antigas intactas
        assert all(l[-1] == 'DEMO' for l in depois[t][1])  # backfill DEMO


def test_idempotente_duas_aberturas_mesmo_resultado(tmp_path):
    db = tmp_path / 'omni.db'
    _banco_vivo_com_dados(db)
    connect(str(db)).close()
    snap1, uv1 = _snapshot(db), _uv(db)
    baks1 = sorted(p.name for p in tmp_path.rglob('*.bak'))
    connect(str(db)).close()
    connect(str(db)).close()
    assert _snapshot(db) == snap1 and _uv(db) == uv1 == 1
    # na versao atual nao ha novo backup
    assert sorted(p.name for p in tmp_path.rglob('*.bak')) == baks1


def test_fail_closed_user_version_maior_que_o_conhecido(tmp_path):
    db = tmp_path / 'omni.db'
    _banco_vivo_com_dados(db)
    c = sqlite3.connect(str(db)); c.execute('PRAGMA user_version = 99'); c.commit(); c.close()
    antes = _snapshot(db)
    with pytest.raises(MigracaoErro):
        connect(str(db))
    assert _uv(db) == 99 and _snapshot(db) == antes  # nada escrito
    assert not list(tmp_path.rglob('*.bak'))  # nem backup


def test_backup_antes_do_passo_e_igual_ao_original(tmp_path):
    db = tmp_path / 'omni.db'
    _banco_vivo_com_dados(db)
    orig = tmp_path / 'orig.db'
    shutil.copy(db, orig)
    antes = _snapshot(orig)
    connect(str(db)).close()
    baks = list((tmp_path / 'backups').glob('omni.db.v0-*.bak'))
    assert len(baks) == 1
    assert _snapshot(baks[0]) == antes and _uv(baks[0]) == 0


def test_banco_novo_nao_gera_backup_e_sobe_para_a_versao_atual(tmp_path):
    db = tmp_path / 'novo' / 'omni.db'
    connect(str(db)).close()
    assert _uv(db) == versao_atual()
    assert not list(db.parent.rglob('*.bak'))


def test_transacao_falha_no_meio_faz_rollback_total(tmp_path, monkeypatch):
    db = tmp_path / 'omni.db'
    _banco_vivo_com_dados(db)
    antes = _snapshot(db)

    def passo_ok(conn):
        conn.execute('CREATE TABLE tmp_novo (x INTEGER)')

    def passo_quebra(conn):
        conn.execute('CREATE TABLE tmp_novo2 (x INTEGER)')
        raise RuntimeError('falha no meio')

    monkeypatch.setattr(migracoes, 'MIGRACOES', [(1, passo_ok), (2, passo_quebra)])
    conn = sqlite3.connect(str(db))
    with pytest.raises(RuntimeError):
        aplica_migracoes(conn, str(db), backup=True)
    # na MESMA conexao: rollback explicito (fechar a conexao tambem descartaria, nao prova nada)
    assert not conn.in_transaction
    assert conn.execute('PRAGMA user_version').fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM sqlite_master WHERE name LIKE 'tmp_novo%'").fetchone()[0] == 0
    conn.close()
    assert _uv(db) == 0  # versao nao subiu (nem a do passo 1)
    assert _snapshot(db) == antes  # nenhuma tabela criada
    assert len(list((tmp_path / 'backups').glob('omni.db.v0-*.bak'))) == 1  # backup feito antes


def test_default_de_producao_connect_sem_argumentos_extras():
    import inspect
    assert list(inspect.signature(connect).parameters) == ['db_path']
    assert versao_atual() == 1


def test_backup_com_wal_ativo_contem_o_que_so_esta_no_wal(tmp_path):
    db = tmp_path / 'omni.db'
    _banco_vivo_com_dados(db)
    seg = sqlite3.connect(str(db))
    assert seg.execute('PRAGMA journal_mode=WAL').fetchone()[0] == 'wal'
    seg.execute('PRAGMA wal_autocheckpoint=0')
    seg.execute("INSERT INTO journal (ts, kind, payload) VALUES (999, 'so_no_wal', '{}')")
    seg.commit()  # linha confirmada, ainda no -wal (sem checkpoint)
    assert (tmp_path / 'omni.db-wal').stat().st_size > 0
    conn = sqlite3.connect(str(db))
    aplica_migracoes(conn, str(db), backup=True)
    conn.close()
    seg.close()
    bak = list((tmp_path / 'backups').glob('omni.db.v0-*.bak'))
    assert len(bak) == 1
    c = sqlite3.connect(str(bak[0]))
    try:
        assert c.execute("SELECT count(*) FROM journal WHERE kind='so_no_wal'").fetchone()[0] == 1
    finally:
        c.close()
    # prova de que copia de arquivo perderia a linha: o .db sozinho nao a tem no momento do backup
    # (garantido por wal_autocheckpoint=0 + wal nao vazio acima)


def test_lock_contention_espera_e_migra(tmp_path):
    import threading
    import time as _t
    db = tmp_path / 'omni.db'
    _banco_vivo_com_dados(db)
    bloqueador = sqlite3.connect(str(db), isolation_level=None, check_same_thread=False)
    bloqueador.execute('BEGIN IMMEDIATE')

    def solta():
        _t.sleep(0.6)
        bloqueador.execute('ROLLBACK')

    th = threading.Thread(target=solta)
    th.start()
    conn = sqlite3.connect(str(db))
    v = aplica_migracoes(conn, str(db), backup=True, busy_timeout_ms=200, tentativas=6, backoff_s=0.2)
    th.join()
    conn.close(); bloqueador.close()
    assert v == 1 and _uv(db) == 1


def test_lock_que_nao_solta_da_erro_claro_e_nao_migra(tmp_path):
    db = tmp_path / 'omni.db'
    _banco_vivo_com_dados(db)
    antes = _snapshot(db)
    bloqueador = sqlite3.connect(str(db), isolation_level=None, check_same_thread=False)
    bloqueador.execute('BEGIN IMMEDIATE')
    conn = sqlite3.connect(str(db))
    with pytest.raises(MigracaoErro, match='NAO aplicada'):
        aplica_migracoes(conn, str(db), backup=True, busy_timeout_ms=50, tentativas=2, backoff_s=0.05)
    conn.close()
    bloqueador.execute('ROLLBACK'); bloqueador.close()
    assert _uv(db) == 0 and _snapshot(db) == antes  # nunca segue sem migrar
    assert not list(tmp_path.rglob('*.bak'))


def test_perdeu_a_corrida_rele_depois_do_lock_e_vira_noop(tmp_path, monkeypatch):
    db = tmp_path / 'omni.db'
    _banco_vivo_com_dados(db)
    c1 = sqlite3.connect(str(db))
    aplica_migracoes(c1, str(db), backup=False)  # "outro processo" migrou
    c1.close()
    snap = _snapshot(db)
    chamadas = []
    monkeypatch.setattr(migracoes, '_backup', lambda *a, **k: chamadas.append(1))
    conn = sqlite3.connect(str(db))
    # leitura PRE-lock mente (0): so a releitura apos o lock revela que ja esta na versao atual
    real = conn

    class Proxy:
        def __init__(self): self.n = 0
        def __getattr__(self, k): return getattr(real, k)
        def execute(self, sql, *a):
            if sql == 'PRAGMA user_version' and self.n == 0:
                self.n += 1
                return real.execute('SELECT 0')
            return real.execute(sql, *a)
    v = aplica_migracoes(Proxy(), str(db), backup=True)
    conn.close()
    assert v == 1 and chamadas == [] and _snapshot(db) == snap  # no-op, sem backup


def test_retencao_mantem_os_5_ultimos(tmp_path):
    db = tmp_path / 'omni.db'
    pasta = tmp_path / 'backups'
    pasta.mkdir()
    import os
    for i in range(7):
        q = pasta / f'omni.db.v0-{1000 + i}.bak'
        q.write_bytes(b'x')
        os.utime(q, (1000 + i, 1000 + i))
    _banco_vivo_com_dados(db)
    connect(str(db)).close()  # cria o 8o backup e poda
    restantes = sorted(q.name for q in pasta.glob('*.bak'))
    assert len(restantes) == migracoes.BACKUPS_MANTIDOS == 5
    assert 'omni.db.v0-1000.bak' not in restantes and 'omni.db.v0-1001.bak' not in restantes
    assert any(n.startswith('omni.db.v0-') and int(n.split('-')[1].split('.')[0]) > 10**9 for n in restantes)  # o novo ficou


def test_backup_roda_dentro_do_lock_depois_do_begin_immediate(tmp_path, monkeypatch):
    db = tmp_path / 'omni.db'
    _banco_vivo_com_dados(db)
    visto = {}
    original = migracoes._backup

    def espia(conn, caminho, de_versao):
        visto['em_transacao'] = conn.in_transaction  # BEGIN IMMEDIATE ja feito
        outro = sqlite3.connect(str(db), timeout=0.05)
        try:
            outro.execute('BEGIN IMMEDIATE')  # escrita concorrente tem de ser barrada
            visto['escrita_entrou'] = True
        except sqlite3.OperationalError:
            visto['escrita_entrou'] = False
        finally:
            outro.close()
        return original(conn, caminho, de_versao)

    monkeypatch.setattr(migracoes, '_backup', espia)
    aplica_migracoes(sqlite3.connect(str(db)), str(db), backup=True)
    assert visto == {'em_transacao': True, 'escrita_entrou': False}
