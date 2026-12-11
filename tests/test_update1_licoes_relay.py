"""Ciclo noturno (#340 motor / PR 3 do painel): montar_status publica a
chave aditiva licoes conforme o contrato da #340 (docs/ciclo-noturno-
painel.md secao 3) a partir da tabela nightly_lessons do ledger.

Decisao do dono: o relay re-ordena por data de criacao desc, deduplica
por agente+data+texto e corta em 20 NO PROPRIO RELAY (nao confia no
painel para cortar); o bloco e reescrito inteiro a cada ciclo; sem
licao valida ou falha de leitura, a chave e OMITIDA (fail-closed como
cerebro_*, painel oculto).

Trava o contrato: (1) so saem licoes validas da operacao mais recente
(agente nos 11 papeis, data de criacao UTC inteira, texto na allowlist
fixa de reflexao — as MESMAS fixtures do validarLicoes da PR 3 do
painel: licao valida, agente fora dos 11, data em ms, texto com
marcador de documento); (2) ordenacao data desc com desempate
deterministico, dedupe por agente+data+texto e teto de 20 no relay;
(3) publica-remove-confirma: publicada com licoes, null depois da
remocao, sem sobra do ciclo anterior (bloco reescrito inteiro; o null
apaga o valor persistido no upsert merge — chave omitida deixaria o
bloco anterior no PostgREST); (4) falha de leitura publica null sem
derrubar o status; (5) SEM cache: recomputado da base a cada ciclo;
(6) chave aditiva em montar_status.
"""
import json
import sqlite3

import engine.application.forex_demo_relay as relay
from engine.agents.memory_ledger import MemoryLedger

# As MESMAS fixtures do validarLicoes da PR 3 do painel
# (web/tests/ciclo-noturno-painel.test.mjs), para motor e painel nao
# divergirem. Os textos sao da allowlist fixa de reflexao do motor
# (engine.data.agent_learning.texto_reflexao_demonstrada).
_TEXTO_WIN = 'Voto acompanhou direção da operação (CALL). Resultado: win.'
_TEXTO_DIV = 'Voto divergiu da direção da operação (CALL). Resultado: win.'
_TEXTO_ABS = ('Abstenção registrada sem voto efetivo. '
              'Resultado da operação: loss.')
# Marcador de documento montado por partes (a guarda de PII do repo
# varre literais), igual ao teste do painel.
_MARCADOR = 'DOT' + '12345678'
_TS = 1796864400


def _db(tmp_path):
    db = tmp_path / 'ledger.db'
    conn = sqlite3.connect(str(db))
    MemoryLedger(conn)  # aplica o DDL (tabela + indice)
    conn.close()
    return db


def _insere(db, rows):
    conn = sqlite3.connect(str(db))
    conn.executemany(
        'INSERT INTO nightly_lessons '
        '(lesson_id, trade_id, agent, lesson_date, lesson_text, created_ts)'
        ' VALUES (?, ?, ?, ?, ?, ?)', rows)
    conn.commit()
    conn.close()


def _linha(lid, trade, agente, ts, texto, dia='2026-12-10'):
    return (lid, trade, agente, dia, texto, ts)


def _status(tmp_path, db, agora=1797000000):
    work = tmp_path / 'work'
    work.mkdir(exist_ok=True)
    return relay.montar_status(work, utc=lambda: float(agora),
                               db_path=str(db))


def test_sem_tabela_ou_sem_db_null_sem_derrubar(tmp_path):
    db = tmp_path / 'vazio.db'
    sqlite3.connect(str(db)).close()  # base sem nightly_lessons
    st = _status(tmp_path, db)
    assert st['licoes'] is None
    assert st['ts_epoch'] == 1797000000  # status segue montado


def test_fixtures_do_painel_motor_nao_diverge(tmp_path):
    """As 4 fixtures do validarLicoes da PR 3: valida passa; agente fora
    dos 11, data em ms e texto com marcador de documento ficam de fora."""
    db = _db(tmp_path)
    _insere(db, [
        _linha('l1', 'op:9', 'favor', _TS, _TEXTO_WIN),
        _linha('l2', 'op:9', 'desconhecido', _TS - 60, _TEXTO_WIN),
        _linha('l3', 'op:9', 'favor', _TS * 1000, _TEXTO_WIN, dia='2026-12-09'),  # ms
        _linha('l4', 'op:9', 'contra', _TS - 120,
               f'Texto com {_MARCADOR} no meio.'),
    ])
    st = _status(tmp_path, db)
    assert st['licoes'] == [{'agente': 'favor', 'data': _TS,
                             'texto': _TEXTO_WIN}]


def test_so_a_operacao_mais_recente_ordenada_desc(tmp_path):
    db = _db(tmp_path)
    _insere(db, [
        _linha('a1', 'op:1', 'favor', _TS + 500, _TEXTO_ABS),  # antiga
        _linha('b1', 'op:2', 'favor', _TS + 1000, _TEXTO_WIN),
        _linha('b2', 'op:2', 'contra', _TS + 900, _TEXTO_DIV),
        _linha('b3', 'op:2', 'analyst_news', _TS + 800, _TEXTO_ABS),
    ])
    st = _status(tmp_path, db)
    assert [l['agente'] for l in st['licoes']] == [
        'favor', 'contra', 'analyst_news']
    assert [l['data'] for l in st['licoes']] == [
        _TS + 1000, _TS + 900, _TS + 800]
    assert all(l['texto'] != _TEXTO_ABS or l['agente'] == 'analyst_news'
               for l in st['licoes'])  # nada da op:1


def test_dedupe_agente_data_texto(tmp_path):
    db = _db(tmp_path)
    _insere(db, [
        _linha('d1', 'op:3', 'favor', _TS, _TEXTO_WIN, dia='2026-12-09'),
        _linha('d2', 'op:3', 'favor', _TS, _TEXTO_WIN, dia='2026-12-10'),
    ])
    st = _status(tmp_path, db)
    assert st['licoes'] == [{'agente': 'favor', 'data': _TS,
                             'texto': _TEXTO_WIN}]


def test_teto_20_cortado_no_relay(tmp_path):
    db = _db(tmp_path)
    rows = [
        _linha(f'c{i:02d}', 'op:4', 'favor', _TS - i * 60, _TEXTO_WIN,
               dia=f'2026-12-{(i % 28) + 1:02d}')
        for i in range(21)
    ]
    _insere(db, rows)
    st = _status(tmp_path, db)
    assert len(st['licoes']) == 20
    assert st['licoes'][0]['data'] == _TS
    assert st['licoes'][19]['data'] == _TS - 19 * 60


def test_publica_remove_confirma_ausencia_e_bloco_reescrito(tmp_path):
    db = _db(tmp_path)
    _insere(db, [_linha('p1', 'op:5', 'favor', _TS, _TEXTO_WIN),
                 _linha('p2', 'op:5', 'contra', _TS - 60, _TEXTO_DIV)])
    st = _status(tmp_path, db, agora=1797000000)
    assert len(st['licoes']) == 2  # publicado

    conn = sqlite3.connect(str(db))
    conn.execute("DELETE FROM nightly_lessons WHERE lesson_id = 'p1'")
    conn.execute("DELETE FROM nightly_lessons WHERE lesson_id = 'p2'")
    conn.commit()
    conn.close()
    st = _status(tmp_path, db, agora=1797000061)
    assert st['licoes'] is None  # removido: null, sem sobra

    # novo ciclo com outro conteudo: o bloco e reescrito INTEIRO
    _insere(db, [_linha('q1', 'op:6', 'analyst_news', _TS + 60,
                        _TEXTO_ABS)])
    st = _status(tmp_path, db, agora=1797000122)
    assert st['licoes'] == [{'agente': 'analyst_news', 'data': _TS + 60,
                             'texto': _TEXTO_ABS}]


def test_sem_cache_ciclo_seguinte_ja_ve_remocao(tmp_path):
    db = _db(tmp_path)
    _insere(db, [_linha('k1', 'op:7', 'favor', _TS, _TEXTO_WIN)])
    um = relay._licoes(str(db))
    conn = sqlite3.connect(str(db))
    conn.execute("DELETE FROM nightly_lessons")
    conn.commit()
    conn.close()
    dois = relay._licoes(str(db))  # ciclo imediatamente seguinte
    assert um == [{'agente': 'favor', 'data': _TS, 'texto': _TEXTO_WIN}]
    assert dois is None


def test_upsert_merge_nao_deixa_licoes_stale(tmp_path):
    """Simula a semantica do upsert merge do PostgREST (so atualiza as
    colunas enviadas) SEM rede nem escrita real: publica -> remove da
    fonte -> publica de novo -> a linha persistida simulada nao pode
    manter licoes antigas. Sem deletar/reinserir a linha de destino."""
    db = _db(tmp_path)
    _insere(db, [_linha('u1', 'op:7', 'favor', _TS, _TEXTO_WIN)])
    linha = {}

    def ciclo(agora):
        st = _status(tmp_path, db, agora=agora)
        payload = dict(st, id=1)  # o que o relay posta (merge-upsert)
        for chave, valor in payload.items():
            linha[chave] = valor  # merge: so as colunas enviadas

    ciclo(1797000000)
    assert linha['licoes'] == [{'agente': 'favor', 'data': _TS,
                                'texto': _TEXTO_WIN}]
    conn = sqlite3.connect(str(db))
    conn.execute("DELETE FROM nightly_lessons")
    conn.commit()
    conn.close()
    ciclo(1797000005)  # ciclo seguinte, mesma linha (sem delete/insert)
    assert 'licoes' in linha and linha['licoes'] is None  # stale apagado


def test_payload_serializa_json_estrito(tmp_path):
    db = _db(tmp_path)
    _insere(db, [_linha('j1', 'op:8', 'favor', _TS, _TEXTO_WIN)])
    st = _status(tmp_path, db)
    assert json.loads(json.dumps(st['licoes'], allow_nan=False)) == st['licoes']
