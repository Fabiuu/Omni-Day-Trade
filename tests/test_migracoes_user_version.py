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
NOVAS_TABELAS_OK = {'medidor_acertos', 'episodio_flags'}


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


def _mesmas_linhas_prefixo(depois_linhas, antes_linhas):
    """Igualdade linha a linha nas colunas ANTIGAS: migracoes so ADITIVAS
    (ex.: conta no v1, abstain/abstain_reason no v3) acrescentam colunas
    ao FINAL; o prefixo precisa ser identico."""
    if not antes_linhas:
        return depois_linhas == antes_linhas
    n = len(antes_linhas[0])
    return [l[:n] for l in depois_linhas] == list(antes_linhas)


def test_migracao_na_copia_do_schema_vivo_nao_perde_nada(tmp_path):
    db = tmp_path / 'omni.db'
    _banco_vivo_com_dados(db)
    assert _uv(db) == 0  # como o omni.db da PC hoje
    antes_obj, antes_tab = _snapshot(db)
    assert sum(len(v[1]) for v in antes_tab.values()) > 20  # nao e vacuo

    connect(str(db)).close()

    depois_obj, depois_tab = _snapshot(db)
    assert _uv(db) == versao_atual() == 5
    # nenhum objeto (tabela/indice/trigger) some; so o permitido aparece
    assert antes_obj <= depois_obj
    assert {n for t, n in depois_obj - antes_obj if t == 'table'} <= NOVAS_TABELAS_OK
    for nome, (cols, linhas) in antes_tab.items():
        dcols, dlinhas = depois_tab[nome]
        assert dcols[:len(cols)] == cols or set(cols) <= set(dcols), nome  # nenhuma coluna some
        assert _mesmas_linhas_prefixo(dlinhas, linhas), nome  # conteudo identico, linha a linha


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
        iconta = depois[t][0].index('conta')
        assert [l[:iconta] for l in depois[t][1]] == antes[t][1]  # linhas antigas intactas
        assert all(l[iconta] == 'DEMO' for l in depois[t][1])  # backfill DEMO


def test_idempotente_duas_aberturas_mesmo_resultado(tmp_path):
    db = tmp_path / 'omni.db'
    _banco_vivo_com_dados(db)
    connect(str(db)).close()
    snap1, uv1 = _snapshot(db), _uv(db)
    baks1 = sorted(p.name for p in tmp_path.rglob('*.bak'))
    connect(str(db)).close()
    connect(str(db)).close()
    assert _snapshot(db) == snap1 and _uv(db) == uv1 == 5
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
    assert versao_atual() == 5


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
    assert v == 5 and _uv(db) == 5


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
    assert v == 5 and chamadas == [] and _snapshot(db) == snap  # no-op, sem backup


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


# ---- F1: episodio_flags como migracao v2 ------------------------------------

def _banco_na_v1(db):
    """Banco real (schema vivo + dados) ja migrado so ate a v1, como estara na PC apos o #96."""
    _banco_vivo_com_dados(db)
    c = sqlite3.connect(str(db))
    for versao, passo in migracoes.MIGRACOES:
        if versao == 1:
            passo(c)
    c.execute('PRAGMA user_version = 1')
    c.commit(); c.close()


def test_v1_para_v2_cria_episodio_flags_sem_perder_nada_e_com_backup(tmp_path, monkeypatch):
    # checagem do estado v2 como passo INTERMEDIARIO (ordem 09/12): com
    # MIGRACOES limitada a v1/v2 o connect sobe so ate 2; depois, com a
    # lista completa, o mesmo banco segue v2 -> v3 sem perder nada.
    monkeypatch.setattr(migracoes, 'MIGRACOES', migracoes.MIGRACOES[:2])
    db = tmp_path / 'omni.db'
    _banco_na_v1(db)
    assert _uv(db) == 1
    antes_obj, antes_tab = _snapshot(db)
    assert 'episodio_flags' not in {n for _, n in antes_obj}
    connect(str(db)).close()
    depois_obj, depois_tab = _snapshot(db)
    assert _uv(db) == 2
    assert antes_obj <= depois_obj
    assert {n for t, n in depois_obj - antes_obj if t == 'table'} == {'episodio_flags'}
    for nome, par in antes_tab.items():
        assert depois_tab[nome] == par, nome  # conteudo identico, linha a linha
    assert len(list((tmp_path / 'backups').glob('omni.db.v1-*.bak'))) == 1
    c = sqlite3.connect(str(db))
    cols = [r[1] for r in c.execute('PRAGMA table_info(episodio_flags)')]
    c.close()
    assert cols == ['episodio_id', 'flag', 'ativa', 'ts_ms']
    # segue v2 -> v3 com a lista completa: so ADITIVO, conteudo intacto
    monkeypatch.undo()
    connect(str(db)).close()
    fim_obj, fim_tab = _snapshot(db)
    assert _uv(db) == 5
    assert depois_obj <= fim_obj
    assert {n for tp, n in fim_obj - depois_obj if tp == 'table'} == set()
    for nome, par in depois_tab.items():
        assert _mesmas_linhas_prefixo(fim_tab[nome][1], par[1]), nome
    c = sqlite3.connect(str(db))
    vcols = {r[1] for r in c.execute('PRAGMA table_info(votes)')}
    c.close()
    assert 'abstain' in vcols and 'abstain_reason' in vcols


def test_v2_idempotente_rodar_de_novo_nao_muda_nada(tmp_path):
    # nome pre-v3 mantido de proposito (ordem 09/12): nodeid nao pode se perder
    db = tmp_path / 'omni.db'
    _banco_na_v1(db)
    connect(str(db)).close()
    snap, bak = _snapshot(db), sorted(p.name for p in tmp_path.rglob('*.bak'))
    connect(str(db)).close(); connect(str(db)).close()
    assert _snapshot(db) == snap and _uv(db) == 5
    assert sorted(p.name for p in tmp_path.rglob('*.bak')) == bak


def test_flags_gravam_por_episodio_na_tabela_da_migracao(tmp_path, monkeypatch):
    from engine.storage.flags_episodio import FLAGS_VALIDAS, FlagsEpisodio
    for k in list(__import__('os').environ):
        if k.startswith('ODT_FLAG_'):
            monkeypatch.delenv(k)
    monkeypatch.setenv('ODT_FLAG_ENABLE_TOKEI_GATE', 'off')
    db = tmp_path / 'omni.db'
    _banco_vivo_com_dados(db)
    connect(str(db)).close()
    f = FlagsEpisodio(str(tmp_path), db_path=str(db))
    flags = f.valida_flags_episodio('ep-1')
    assert flags['ODT_FLAG_ENABLE_TOKEI_GATE'] is False
    f.valida_flags_episodio('ep-1')  # mesmo episodio, mesmas flags: no-op idempotente
    c = sqlite3.connect(str(db))
    linhas = dict(c.execute("SELECT flag, ativa FROM episodio_flags WHERE episodio_id='ep-1'").fetchall())
    total = c.execute('SELECT count(*) FROM episodio_flags').fetchone()[0]
    c.close()
    assert set(linhas) == set(FLAGS_VALIDAS) and total == len(FLAGS_VALIDAS)
    from engine.storage.flags_episodio import FLAGS_DEFAULT_DESLIGADA
    desligadas = set(FLAGS_DEFAULT_DESLIGADA) | {'ODT_FLAG_ENABLE_TOKEI_GATE'}
    assert linhas['ODT_FLAG_ENABLE_TOKEI_GATE'] == 0
    assert all(linhas[k] == 0 for k in desligadas)
    assert all(v == 1 for k, v in linhas.items() if k not in desligadas)


def test_flags_divergentes_para_o_mesmo_episodio_recusa(tmp_path, monkeypatch):
    from engine.storage.flags_episodio import FlagsEpisodio
    for k in list(__import__('os').environ):
        if k.startswith('ODT_FLAG_'):
            monkeypatch.delenv(k)
    db = tmp_path / 'omni.db'
    _banco_vivo_com_dados(db)
    connect(str(db)).close()
    f = FlagsEpisodio(str(tmp_path), db_path=str(db))
    f.valida_flags_episodio('ep-2')
    monkeypatch.setenv('ODT_FLAG_ENABLE_PROFIT_FLOOR', '0')
    with pytest.raises(ValueError, match='flags_episodio_divergentes'):
        f.valida_flags_episodio('ep-2')
    c = sqlite3.connect(str(db))
    assert c.execute("SELECT ativa FROM episodio_flags WHERE episodio_id='ep-2' AND flag='ODT_FLAG_ENABLE_PROFIT_FLOOR'").fetchone()[0] == 1  # nada foi sobrescrito
    c.close()


def test_sem_tabela_ou_sem_banco_fail_closed_e_nunca_cria(tmp_path, monkeypatch):
    from engine.storage.flags_episodio import FlagsEpisodio
    for k in list(__import__('os').environ):
        if k.startswith('ODT_FLAG_'):
            monkeypatch.delenv(k)
    # banco na v1: tabela ausente => recusa e NAO cria a tabela em runtime
    db = tmp_path / 'omni.db'
    _banco_na_v1(db)
    with pytest.raises(ValueError, match='episodio_flags_ausente'):
        FlagsEpisodio(str(tmp_path), db_path=str(db)).valida_flags_episodio('ep-3')
    c = sqlite3.connect(str(db))
    assert c.execute("SELECT count(*) FROM sqlite_master WHERE name='episodio_flags'").fetchone()[0] == 0
    c.close()
    # banco inexistente: recusa e NAO cria o arquivo
    ausente = tmp_path / 'nao_existe.db'
    with pytest.raises(ValueError, match='flags_episodio_nao_gravadas'):
        FlagsEpisodio(str(tmp_path), db_path=str(ausente)).valida_flags_episodio('ep-3')
    assert not ausente.exists()


def test_sem_db_path_comportamento_antigo_so_log(tmp_path, monkeypatch):
    from engine.storage.flags_episodio import FlagsEpisodio
    for k in list(__import__('os').environ):
        if k.startswith('ODT_FLAG_'):
            monkeypatch.delenv(k)
    assert FlagsEpisodio(str(tmp_path)).valida_flags_episodio('ep-4')
    assert list(tmp_path.iterdir()) == []


def test_caminho_0_para_2_direto_na_copia_do_schema_real_sem_perda_e_idempotente(tmp_path, monkeypatch):
    # nome pre-v3 mantido de proposito (ordem 09/12): nodeid nao pode se perder;
    # o caminho agora e 0 -> 5 (v2/v3 = passos intermediarios, coberto acima)
    """A PC vai de user_version 0 direto para 5 no instalador final (ordem 08:04:25)."""
    from engine.storage.flags_episodio import FlagsEpisodio
    for k in list(__import__('os').environ):
        if k.startswith('ODT_FLAG_'):
            monkeypatch.delenv(k)
    db = tmp_path / 'omni.db'
    _banco_vivo_com_dados(db)
    assert _uv(db) == 0
    antes_obj, antes_tab = _snapshot(db)
    assert sum(len(v[1]) for v in antes_tab.values()) > 20  # com dados, nao vacuo
    connect(str(db)).close()  # um unico connect(): 0 -> 5
    assert _uv(db) == 5
    depois_obj, depois_tab = _snapshot(db)
    assert antes_obj <= depois_obj
    assert {n for t, n in depois_obj - antes_obj if t == 'table'} == {'medidor_acertos', 'episodio_flags'}
    for nome, par in antes_tab.items():
        assert _mesmas_linhas_prefixo(depois_tab[nome][1], par[1]), nome  # nada se perde, linha a linha
    baks = sorted(p.name for p in (tmp_path / 'backups').glob('*.bak'))
    assert len(baks) == 1 and baks[0].startswith('omni.db.v0-')  # um backup, da versao 0
    snap = _snapshot(db)
    connect(str(db)).close(); connect(str(db)).close()  # idempotente
    assert _snapshot(db) == snap and _uv(db) == 5
    assert sorted(p.name for p in (tmp_path / 'backups').glob('*.bak')) == baks
    FlagsEpisodio(str(tmp_path), db_path=str(db)).valida_flags_episodio('ep-0-para-2')  # tabela utilizavel


def test_v4_medidor_antigo_sem_origem_sobe_sem_perder_linha(tmp_path):
    db = tmp_path / 'omni.db'
    _banco_vivo_com_dados(db)
    conn = sqlite3.connect(str(db))
    conn.execute("CREATE TABLE medidor_acertos (id INTEGER PRIMARY KEY AUTOINCREMENT, par TEXT NOT NULL, hora INTEGER NOT NULL, direcao TEXT NOT NULL, agente TEXT NOT NULL, acertos INTEGER NOT NULL, erros INTEGER NOT NULL, ev_total REAL NOT NULL, ev_agregado REAL NOT NULL, episodio_id TEXT NOT NULL, created_at INTEGER NOT NULL)")
    conn.execute("INSERT INTO medidor_acertos (par,hora,direcao,agente,acertos,erros,ev_total,ev_agregado,episodio_id,created_at) VALUES ('frxEURUSD',1,'CALL','all',1,0,0.9,0.9,'ep-antigo',1)")
    conn.execute('PRAGMA user_version = 3')
    conn.commit(); conn.close()
    connect(str(db)).close()
    conn = sqlite3.connect(str(db))
    cols = [r[1] for r in conn.execute('PRAGMA table_info(medidor_acertos)')]
    row = conn.execute('SELECT par, origem FROM medidor_acertos').fetchone()
    conn.close()
    assert _uv(db) == 5 and 'origem' in cols
    assert row == ('frxEURUSD', 'real')
