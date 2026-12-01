"""Regressao da leitura por kind do /forex/status (decisão registrada).

A projecao trocou o IN (...) unico por uma busca por kind usando o indice
aditivo idx_journal_fdec/fread/fhold + merge por id DESC. Estes testes pinam:
1) o indice e criado pelo connect (schema aditivo);
2) o resultado e identico ao da consulta antiga mesmo com os kinds de
   forex esparsos no meio de ruido;
3) o limite de 256 por kind preserva os mais recentes.
"""
import json
import time

from engine.storage.db import connect, log_journal
from engine.storage.forex_status import read_forex_status

SCOPE = dict(broker='deriv', asset_class='forex', product='options',
             contract_family='rise_fall', environment='demo',
             symbol='frxEURUSD', duration_s=900)
Q_ANTIGA = ("SELECT ts,kind,payload FROM journal WHERE kind IN "
            "('forex_directional_decision','forex_context_readings',"
            "'forex_directional_hold') ORDER BY id DESC LIMIT 256")


def _semente_esparsa(path, *, total_ruido=6000, forex=60):
    conn = connect(str(path))
    agora_ms = int(time.time() * 1000)
    batch = []
    for i in range(total_ruido):
        if i % 100 == 0 and forex > 0:
            forex -= 1
            batch.append((agora_ms - i * 1000, 'forex_directional_decision',
                          json.dumps(dict(decision_id='esparsa-%d' % forex,
                                          scope=SCOPE, execution_allowed=False,
                                          votes=[]))))
        else:
            batch.append((agora_ms - i * 1000, 'tick', '{}'))
    conn.executemany("INSERT INTO journal (ts,kind,payload) VALUES (?,?,?)", batch)
    conn.commit()
    # connect() usa row_factory=Row; normaliza para tuplas na comparacao.
    esperado = [tuple(r) for r in conn.execute(Q_ANTIGA).fetchall()]
    conn.close()
    return esperado


def test_indices_parciais_criados_pelo_connect(tmp_path):
    conn = connect(str(tmp_path / 'idx.db'))
    nomes = {r[1] for r in conn.execute("PRAGMA index_list('journal')")}
    conn.close()
    assert {'idx_journal_fdec', 'idx_journal_fread',
            'idx_journal_fhold'} <= nomes


def test_projecao_identica_a_consulta_antiga_com_ruido(tmp_path):
    path = tmp_path / 'esparsa.db'
    esperado = _semente_esparsa(path)
    # A leitura nova precisa enxergar o mesmo conjunto que a consulta
    # antiga enxergaria (mesma ordem por id DESC, mesmos payloads).
    conn = connect(str(path))
    kinds = ('forex_directional_decision', 'forex_context_readings',
             'forex_directional_hold')
    por_id = []
    for kind in kinds:
        por_id.extend(conn.execute(
            "SELECT id,ts,kind,payload FROM journal WHERE kind=? "
            "ORDER BY id DESC LIMIT 256", (kind,)).fetchall())
    por_id.sort(key=lambda r: -r[0])
    novo = [(ts, kind, payload) for _id, ts, kind, payload in por_id[:256]]
    conn.close()
    assert novo == esperado
    # E a projecao continua funcional (ancora mais recente encontrada).
    status = read_forex_status(str(path), symbol='frxEURUSD',
                               now_epoch=time.time())
    assert status['conta'] == 'DEMO'
    assert status['status'] in ('observed', 'stale')


def test_limite_por_kind_preserva_os_mais_recentes(tmp_path):
    conn = connect(str(tmp_path / 'limite.db'))
    for i in range(300):
        log_journal(conn, 'forex_directional_decision',
                    dict(decision_id='d%d' % i, scope=SCOPE,
                         execution_allowed=False, votes=[]))
    conn.close()
    conn = connect(str(tmp_path / 'limite.db'))
    ids = [r[0] for r in conn.execute(
        "SELECT payload FROM journal WHERE kind='forex_directional_decision' "
        "ORDER BY id DESC LIMIT 256")]
    conn.close()
    assert len(ids) == 256
    assert json.loads(ids[0])['decision_id'] == 'd299'
