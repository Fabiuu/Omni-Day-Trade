"""Item C: wiring in-app da revisao semanal de domingo (lote A-B-C).

Trava o contrato: (1) relogio-domingo gera relatorio + marca; (2) re-run
na mesma semana = no-op; (3) conteudo identico a chamada direta
(tolerancia zero); (4) falha injetada = registra_falha + journal de
erro e nada sobe para o ciclo; (5) segunda sem o relatorio da semana
que fechou = alerta no status (journal), uma unica vez; (6) replay
explicito (flag ODT_GOLDEN_REPLAY do golden/fixture) = no-op total, e
SEM a flag data atrasada/adiantada no vivo segue gerando normal.
"""
import calendar
import json
import sqlite3

import scripts.aceite_1_live_demo as runner
from engine.data.revisao_semanal import revisar
from engine.reporting_desempenho import carregar_ops

# domingo 2026-12-06 12:00 BRT = 15:00 UTC (semana 2026-W49)
DOMINGO = calendar.timegm((2026, 12, 6, 15, 0, 0))
SEGUNDA = calendar.timegm((2026, 12, 7, 15, 0, 0))  # segunda seguinte
QUARTA = calendar.timegm((2026, 12, 2, 15, 0, 0))  # quarta 12:00 BRT


def _conn():
    conn = sqlite3.connect(':memory:', isolation_level=None)
    conn.execute('CREATE TABLE journal(id INTEGER PRIMARY KEY'
                 ' AUTOINCREMENT, ts INTEGER NOT NULL,'
                 ' kind TEXT NOT NULL, payload TEXT NOT NULL)')
    conn.execute('CREATE TABLE engine_state(key TEXT PRIMARY KEY,'
                 ' value TEXT NOT NULL)')
    return conn


def _work(tmp_path):
    demo = tmp_path / 'ops' / 'DEMO'
    demo.mkdir(parents=True)
    ops = [
        {'decided_at': DOMINGO - 86400, 'result': 'win', 'profit': 0.95,
         'symbol': 'frxEURUSD', 'conta': 'DEMO'},
        {'decided_at': DOMINGO - 2 * 86400, 'result': 'loss',
         'profit': -1.0, 'symbol': 'frxEURUSD', 'conta': 'DEMO'},
        # fora da janela da semana: nunca entra
        {'decided_at': DOMINGO - 9 * 86400, 'result': 'win',
         'profit': 0.95, 'symbol': 'frxGBPUSD', 'conta': 'DEMO'},
    ]
    for i, op in enumerate(ops):
        (demo / ('op%d.json' % i)).write_text(json.dumps(op),
                                              encoding='utf-8')
    return tmp_path


def _journal_rows(conn, kind):
    return conn.execute('SELECT payload FROM journal WHERE kind=?',
                        (kind,)).fetchall()


def test_domingo_gera_relatorio_e_marca(tmp_path):
    conn = _conn()
    logs = []
    rel = runner._revisao_semanal_talvez(
        conn, _work(tmp_path), DOMINGO,
        log_cycle=lambda **f: logs.append(f))
    assert rel is not None and rel['estado'] == 'ok'
    assert rel['ops'] == 2 and rel['liquidadas'] == 2
    rows = _journal_rows(conn, 'revisao_semanal')
    assert len(rows) == 1
    marc = conn.execute('SELECT value FROM engine_state WHERE key=?',
                        ('revisao_semanal:2026-W49',)).fetchone()
    assert marc == (str(DOMINGO),)
    assert any(l.get('gate_reason') == 'revisao_semanal' for l in logs)


def test_mesma_semana_e_noop_e_fora_de_domingo_nao_roda(tmp_path):
    conn = _conn()
    w = _work(tmp_path)
    assert runner._revisao_semanal_talvez(conn, w, DOMINGO) is not None
    # segunda execucao na mesma semana: no-op, sem journal novo
    assert runner._revisao_semanal_talvez(conn, w, DOMINGO + 3600) is None
    assert len(_journal_rows(conn, 'revisao_semanal')) == 1
    # fora de domingo (e fora de segunda): nao roda, nao alerta
    conn2 = _conn()
    assert runner._revisao_semanal_talvez(conn2, w, QUARTA) is None
    assert _journal_rows(conn2, 'revisao_semanal') == []
    assert _journal_rows(conn2, 'revisao_semanal_atrasada') == []


def test_conteudo_identico_a_consulta_direta(tmp_path):
    conn = _conn()
    w = _work(tmp_path)
    esperado = revisar(carregar_ops(w / 'ops'), DOMINGO)
    runner._revisao_semanal_talvez(conn, w, DOMINGO)
    payload = json.loads(_journal_rows(conn, 'revisao_semanal')[0][0])
    assert payload['semana'] == '2026-W49'
    relatorio = payload['relatorio']
    medicao = relatorio.pop('medicao')
    assert relatorio == esperado  # base identica, tolerancia zero
    # secoes de medicao somente-leitura ligadas no mesmo relatorio;
    # banco de teste sem tabelas de ordens: secao falha fechada/isolada
    assert set(medicao) == {'breakeven', 'medidor_flags',
                            'criterio_desligar', 'carimbo_flags', 'raiox'}
    assert medicao['breakeven'] == {'erro': 'OperationalError'}
    assert medicao['raiox']['operacoes'] == 0


def test_segunda_sem_relatorio_alerta_uma_vez(tmp_path):
    # segunda chegou e a semana que fechou (2026-W49) NAO tem relatorio:
    # alerta no status (journal + log_cycle), uma unica vez, sem gerar
    # o relatorio atrasado (fail-closed: a omissao sobe para o dono).
    conn = _conn()
    w = _work(tmp_path)
    logs = []
    log_cycle = lambda **f: logs.append(f)  # noqa: E731
    assert runner._revisao_semanal_talvez(conn, w, SEGUNDA,
                                          log_cycle=log_cycle) is None
    rows = _journal_rows(conn, 'revisao_semanal_atrasada')
    assert len(rows) == 1
    assert json.loads(rows[0][0])['semana'] == '2026-W49'
    assert conn.execute('SELECT value FROM engine_state WHERE key=?',
                        ('revisao_semanal_atrasada:2026-W49',)).fetchone()
    assert any(l.get('gate_reason') == 'revisao_semanal_atrasada'
               for l in logs)
    # segunda chamada na mesma segunda: no-op, sem alerta duplicado
    assert runner._revisao_semanal_talvez(conn, w, SEGUNDA + 3600,
                                          log_cycle=log_cycle) is None
    assert len(_journal_rows(conn, 'revisao_semanal_atrasada')) == 1
    assert _journal_rows(conn, 'revisao_semanal') == []
    # com o relatorio da semana presente: segunda passa limpa
    conn2 = _conn()
    from engine.storage.db import set_engine_state
    set_engine_state(conn2, 'revisao_semanal:2026-W49', str(DOMINGO))
    assert runner._revisao_semanal_talvez(conn2, w, SEGUNDA) is None
    assert _journal_rows(conn2, 'revisao_semanal_atrasada') == []


def test_falha_injetada_nao_sobe_e_nao_marca(tmp_path):
    # banco SEM a tabela journal: a gravacao falha, registra_falha
    # conta, o erro sai no journal proprio quando possivel e o ciclo
    # segue (nada sobe, semana NAO marcada = tenta de novo na proxima).
    conn = sqlite3.connect(':memory:', isolation_level=None)
    conn.execute('CREATE TABLE engine_state(key TEXT PRIMARY KEY,'
                 ' value TEXT NOT NULL)')
    rel = runner._revisao_semanal_talvez(conn, _work(tmp_path), DOMINGO)
    assert rel is None
    assert conn.execute('SELECT COUNT(*) FROM engine_state').fetchone()[0] == 0


def test_replay_explicito_e_noop_e_vivo_atrasado_gera(tmp_path,
                                                      monkeypatch):
    # Regra do dono (03/12): replay se detecta por FLAG EXPLICITA
    # (ODT_GOLDEN_REPLAY, pinada pelo golden/fixtures), NUNCA por
    # relogio - um ciclo vivo atrasado ou PC que volta de suspensao
    # NAO pode perder o relatorio de domingo calado.
    conn = _conn()
    w = _work(tmp_path)
    monkeypatch.setenv('ODT_GOLDEN_REPLAY', '1')
    for ts in (DOMINGO, SEGUNDA):
        assert runner._revisao_semanal_talvez(conn, w, ts) is None
    assert _journal_rows(conn, 'revisao_semanal') == []
    assert _journal_rows(conn, 'revisao_semanal_atrasada') == []
    assert conn.execute('SELECT COUNT(*) FROM engine_state'
                        ).fetchone()[0] == 0
    # sem a flag, o MESMO relogio (vivo atrasado/adiantado) gera normal
    monkeypatch.delenv('ODT_GOLDEN_REPLAY')
    conn2 = _conn()
    rel = runner._revisao_semanal_talvez(conn2, w, DOMINGO)
    assert rel is not None and rel['estado'] == 'ok'
    assert len(_journal_rows(conn2, 'revisao_semanal')) == 1
