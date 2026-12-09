"""Issue #270 (ABSTAIN SQLite, migração v3): colunas opcionais abstain /
abstain_reason em votes. Compat: default NULL, INSERTs antigos seguem
valendo, linhas antigas intactas. NULL NUNCA é voto contra (approve=0
continua sendo o "contra").
"""
import sqlite3
from pathlib import Path

from engine.storage import migracoes
from engine.storage.migracoes import aplica_migracoes

SCHEMA_VIVO = Path(__file__).parent / 'fixtures' / 'omni_live_schema.sql'

# INSERT no formato REAL da produção pre-v3 (orquestrador/runner atuais):
_INSERT_ANTIGO = (
    "INSERT INTO votes(signal_id,agent_name,approve,confidence,rationale,"
    "conta) VALUES(?,?,?,?,?,'DEMO')"
)

# votos antigos realistas (mesmos agentes/razões do ciclo real)
_VOTOS_ANTIGOS = [
    (1, 'favor', 1, 0.72, 'estrutura de alta + pullback segurando'),
    (1, 'contra', 0, 0.61, 'pavio superior em resistencia'),
    (1, 'analyst_news', 0, 0.0, ''),
    (1, 'fcc', 1, 0.55, 'consenso parcial'),
    (2, 'favor', 0, 0.40, 'sem follow-through'),
    (2, 'contra', 1, 0.66, 'fluxo vendedor'),
]


def _conn_schema_vivo(tmp_path):
    db = tmp_path / 't.db'
    conn = sqlite3.connect(str(db), isolation_level=None)
    conn.executescript(SCHEMA_VIVO.read_text(encoding='utf-8'))
    return conn, db


def _sobe_ate_v2(conn):
    """Estado v2 REAL: aplica os passos v1/v2 pelo código de migração."""
    migracoes._v1_baseline(conn)
    migracoes._v2_episodio_flags(conn)
    conn.execute('PRAGMA user_version = 2')


def _popula_sinais(conn):
    conn.execute(
        "INSERT INTO signals(symbol,epoch,regime,indicators,conta)"
        " VALUES('frxEURUSD',1700000100,'live','{}','DEMO')")
    conn.execute(
        "INSERT INTO signals(symbol,epoch,regime,indicators,conta)"
        " VALUES('frxGBPUSD',1700001000,'live','{}','DEMO')")


def test_migracao_v3_cria_colunas(tmp_path):
    conn, db = _conn_schema_vivo(tmp_path)
    assert aplica_migracoes(conn, str(db), backup=False) == 3
    cols = {r[1] for r in conn.execute('PRAGMA table_info(votes)')}
    assert 'abstain' in cols and 'abstain_reason' in cols
    conn.close()


def test_migracao_v3_idempotente_duas_vezes(tmp_path):
    conn, db = _conn_schema_vivo(tmp_path)
    assert aplica_migracoes(conn, str(db), backup=False) == 3
    # segunda abertura/rodada: no-op, versão segue 3
    assert aplica_migracoes(conn, str(db), backup=False) == 3
    # passo v3 direto de novo: PRAGMA table_info guarda, sem erro
    migracoes._v3_abstain_votes(conn)
    cols = [r[1] for r in conn.execute('PRAGMA table_info(votes)')]
    assert cols.count('abstain') == 1 and cols.count('abstain_reason') == 1
    conn.close()


def test_banco_v2_com_votos_antigos_fixture_real_sobe_sem_perder_nada(tmp_path):
    conn, db = _conn_schema_vivo(tmp_path)
    _sobe_ate_v2(conn)
    _popula_sinais(conn)
    cols_v2 = {r[1] for r in conn.execute('PRAGMA table_info(votes)')}
    assert 'abstain' not in cols_v2  # estado v2 real: sem a coluna
    for v in _VOTOS_ANTIGOS:
        conn.execute(_INSERT_ANTIGO, v)
    antes = conn.execute(
        'SELECT signal_id,agent_name,approve,confidence,rationale,conta'
        ' FROM votes ORDER BY rowid').fetchall()
    assert len(antes) == len(_VOTOS_ANTIGOS)
    assert aplica_migracoes(conn, str(db), backup=False) == 3
    depois = conn.execute(
        'SELECT signal_id,agent_name,approve,confidence,rationale,conta,'
        'abstain,abstain_reason FROM votes ORDER BY rowid').fetchall()
    # linhas antigas byte-a-byte intactas nas colunas antigas...
    assert [r[:6] for r in depois] == [tuple(r) for r in antes]
    # ...e abstain NULL (NUNCA vira voto contra: approve fica como estava)
    assert all(r[6] is None and r[7] is None for r in depois)
    conn.close()


def _sel(result=None):
    return type('S', (), {'result': result})()


def _collected():
    return {'records': {
        'analyst_news': {'status': 'unavailable', 'action': None,
                         'confidence': None,
                         'reason_code': 'no_fresh_news'},
        'favor': {'status': 'available', 'action': 'CALL',
                  'confidence': 0.7},
        'contra': {'status': 'unavailable', 'action': None,
                   'reason_code': 'invalid_parse'},
    }}


def test_insert_panel_db_marca_abstain(tmp_path):
    import scripts.aceite_1_live_demo as runner
    conn, db = _conn_schema_vivo(tmp_path)
    aplica_migracoes(conn, str(db), backup=False)
    runner._persist_panel_cycle(conn, symbol='frxEURUSD', epoch=123,
                                collected=_collected(), selection=_sel())
    rows = {r[0]: r for r in conn.execute(
        'SELECT agent_name, approve, abstain, abstain_reason FROM votes')}
    assert rows['analyst_news'][2] == 1
    assert rows['analyst_news'][3] == 'no_fresh_news'
    assert rows['favor'][2] is None      # voto normal: NULL
    assert rows['contra'][2] is None     # falha LLM NAO e abstain
    assert rows['favor'][1] == 1         # approve antigo intacto
    conn.close()


def test_insert_antigo_sem_colunas_segue_valendo(tmp_path):
    # orquestrador/produção com o INSERT ANTIGO funciona no schema migrado
    conn, db = _conn_schema_vivo(tmp_path)
    aplica_migracoes(conn, str(db), backup=False)
    _popula_sinais(conn)
    conn.execute(_INSERT_ANTIGO, _VOTOS_ANTIGOS[0])
    row = conn.execute(
        'SELECT approve, abstain, abstain_reason FROM votes').fetchone()
    assert row == (1, None, None)
    conn.close()


# --- GUARDA (ordem 09/12): nenhum consumidor pode ler votes.abstain sem
# tratar NULL como "não registrado". A verificação de hoje (nenhum
# consumidor lê a coluna) não pode envelhecer: este teste FALHA se um
# arquivo novo tocar a coluna fora da lista de revisados. Para adicionar
# um consumidor legítimo: tratar NULL como "não registrado" (nunca como
# voto contra) e incluir o arquivo em _ARQUIVOS_REVISADOS com o motivo.

_RAIZ = Path(__file__).resolve().parents[1]
_ARQUIVOS_REVISADOS = {
    'engine/storage/migracoes.py',       # define a coluna (DDL da v3)
    'engine/storage/panel_json.py',      # _RC_ABSTAIN_PANEL (conjunto de reasons)
    'scripts/aceite_1_live_demo.py',     # escritor: marca abstain no INSERT
}
_RE_VOTES = __import__('re').compile(
    r"(?i)(from|into|update|table_info\(\s*['\"])\s*votes\b")


def _violacoes_guarda(raiz):
    """Arquivos (.py E .sql — cobre SQL cru) que tocam 'abstain' E a
    tabela votes fora da lista de revisados. Cobre acesso Python e SQL
    cru em string (SELECT ... abstain ... FROM votes; WHERE abstain)."""
    violacoes = []
    for base in ('engine', 'scripts', 'analysis'):
        pasta = raiz / base
        if not pasta.is_dir():
            continue
        for arq in sorted(list(pasta.rglob('*.py'))
                          + list(pasta.rglob('*.sql'))):
            rel = arq.relative_to(raiz).as_posix()
            if rel in _ARQUIVOS_REVISADOS:
                continue
            try:
                fonte = arq.read_text(encoding='utf-8')
            except UnicodeDecodeError:
                continue
            if 'abstain' in fonte and _RE_VOTES.search(fonte):
                violacoes.append(rel)
    return violacoes


def test_guarda_consumidor_de_votes_abstain_trata_null():
    violacoes = _violacoes_guarda(_RAIZ)
    assert violacoes == [], (
        'consumidor novo de votes.abstain sem revisão de NULL '
        '("não registrado", nunca voto contra): ' + ', '.join(violacoes))


def test_guarda_autoteste_planta_leitura_proibida_e_falha(tmp_path):
    """Anti-falso-verde (ordem 09/12): planta leituras proibidas num
    diretório temporário e PROVA que a guarda as pega."""
    eng = tmp_path / 'engine' / 'consumidor'
    eng.mkdir(parents=True)
    # acesso Python
    (eng / 'leitor_py.py').write_text(
        "rows = conn.execute('SELECT abstain FROM votes').fetchall()\n",
        encoding='utf-8')
    # SQL cru em string (WHERE)
    (eng / 'leitor_where.py').write_text(
        'SQL = "SELECT agent_name FROM votes WHERE abstain IS NULL"\n',
        encoding='utf-8')
    # arquivo .sql cru
    (eng / 'consulta.sql').write_text(
        'SELECT abstain, abstain_reason FROM votes;\n', encoding='utf-8')
    # arquivo limpo: 'abstain' sem tocar votes -> NAO flagged
    (eng / 'limpo.py').write_text(
        "DICT = {'abstain': 'sem evidencia'}\n", encoding='utf-8')
    achados = _violacoes_guarda(tmp_path)
    assert 'engine/consumidor/leitor_py.py' in achados
    assert 'engine/consumidor/leitor_where.py' in achados
    assert 'engine/consumidor/consulta.sql' in achados
    assert 'engine/consumidor/limpo.py' not in achados


def test_persist_dois_ramos_migrado_grava_legado_insert_antigo_com_warning(
        tmp_path, caplog):
    import logging
    import scripts.aceite_1_live_demo as runner

    # ramo 1: banco MIGRADO grava abstain=1 + reason
    conn, db = _conn_schema_vivo(tmp_path)
    aplica_migracoes(conn, str(db), backup=False)
    runner._persist_panel_cycle(conn, symbol='frxEURUSD', epoch=123,
                                collected=_collected(), selection=_sel())
    row = conn.execute(
        "SELECT abstain, abstain_reason FROM votes"
        " WHERE agent_name='analyst_news'").fetchone()
    assert row == (1, 'no_fresh_news')
    conn.close()

    # ramo 2: banco LEGADO (schema montado na mao, sem migrar) usa o
    # INSERT antigo e emite WARNING uma vez por conexao
    db2 = tmp_path / 'legado.db'
    conn2 = sqlite3.connect(str(db2), isolation_level=None)
    conn2.executescript(SCHEMA_VIVO.read_text(encoding='utf-8'))
    # votes sem conta/abstain: recria no formato pre-v1 minimo + conta
    # (o INSERT antigo nomeia conta; schema vivo pre-migracao ja tem votes
    # sem as colunas novas)
    cols = {r[1] for r in conn2.execute('PRAGMA table_info(votes)')}
    assert 'abstain' not in cols
    with caplog.at_level(logging.WARNING, logger='odt.panel'):
        runner._persist_panel_cycle(conn2, symbol='frxEURUSD', epoch=123,
                                    collected=_collected(),
                                    selection=_sel())
    avisos = [r for r in caplog.records
              if 'migração v3 não aplicada' in r.getMessage()]
    assert len(avisos) == 1
    row2 = conn2.execute(
        "SELECT approve, confidence FROM votes"
        " WHERE agent_name='analyst_news'").fetchone()
    assert row2 == (0, 0.0)  # colunas antigas, comportamento pre-v3
    conn2.close()


def test_warning_reconexao_avisa_de_novo_1x(tmp_path, caplog):
    """Ordem 09:17 09/12: o aviso NAO pode ficar mudo pra sempre — numa
    conexao NOVA (reconexao) ele sai de novo, exatamente 1x."""
    import logging
    import scripts.aceite_1_live_demo as runner

    def _conn_legado(nome):
        db = tmp_path / nome
        c = sqlite3.connect(str(db), isolation_level=None)
        c.executescript(SCHEMA_VIVO.read_text(encoding='utf-8'))
        assert 'abstain' not in {
            r[1] for r in c.execute('PRAGMA table_info(votes)')}
        return c

    with caplog.at_level(logging.WARNING, logger='odt.panel'):
        c1 = _conn_legado('a.db')
        runner._persist_panel_cycle(c1, symbol='frxEURUSD', epoch=1,
                                    collected=_collected(),
                                    selection=_sel())
        n1 = len([r for r in caplog.records
                  if 'migração v3 não aplicada' in r.getMessage()])
        assert n1 == 1  # 1x na primeira conexao
        # segundo ciclo na MESMA conexao: nao repete
        runner._persist_panel_cycle(c1, symbol='frxEURUSD', epoch=2,
                                    collected=_collected(),
                                    selection=_sel())
        n2 = len([r for r in caplog.records
                  if 'migração v3 não aplicada' in r.getMessage()])
        assert n2 == 1
        c1.close()
        del c1
        # RECONEXAO: conexao nova, aviso sai de novo 1x
        c2 = _conn_legado('b.db')
        runner._persist_panel_cycle(c2, symbol='frxEURUSD', epoch=3,
                                    collected=_collected(),
                                    selection=_sel())
        n3 = len([r for r in caplog.records
                  if 'migração v3 não aplicada' in r.getMessage()])
        assert n3 == 2
        c2.close()


def test_registro_warning_limitado_sem_vazamento_24h(tmp_path, caplog):
    """Ordem 09:31 09/12: sqlite3.Connection NAO aceita weakref (provado)
    e close() nao e interceptavel — o registro de avisos e LIMITADO (FIFO)
    pra nao reter conexoes pra sempre num app que roda 24h.
    Ordem 09:42 09/12: o descarte do FIFO loga WARNING (nunca silencioso)."""
    import logging
    import weakref
    import scripts.aceite_1_live_demo as runner

    # premissa do desenho: weakref nao existe pra sqlite3.Connection
    with __import__('pytest').raises(TypeError):
        weakref.ref(sqlite3.connect(':memory:'))

    # registro GLOBAL: testes anteriores podem ter deixado entradas —
    # comeca do zero pra contagem de descartes ser deterministica
    runner._WARN_SEM_ABSTAIN.clear()
    with caplog.at_level(logging.WARNING, logger='odt.panel'):
        conns = []
        total = runner._WARN_SEM_ABSTAIN_MAX + 4
        for i in range(total):
            c = sqlite3.connect(str(tmp_path / f'c{i}.db'),
                                isolation_level=None)
            c.executescript(SCHEMA_VIVO.read_text(encoding='utf-8'))
            runner._votes_tem_abstain(c)
            conns.append(c)
        # registro LIMITADO: nao cresce alem do teto
        assert len(runner._WARN_SEM_ABSTAIN) <= runner._WARN_SEM_ABSTAIN_MAX
        # cada conexao nova avisou 1x
        avisos = [r for r in caplog.records
                  if 'migração v3 não aplicada' in r.getMessage()]
        assert len(avisos) == total
        # descarte do FIFO logado 1x por entrada descartada (ordem 09:42)
        descartes = [r for r in caplog.records
                     if 'descartada' in r.getMessage()]
        assert len(descartes) == total - runner._WARN_SEM_ABSTAIN_MAX
        for c in conns:
            c.close()
    runner._WARN_SEM_ABSTAIN.clear()
