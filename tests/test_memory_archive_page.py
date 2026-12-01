"""read_archive_page bounded: partição por binding real, keyset, fail-closed."""
import os
import sqlite3

import pytest

from engine.agents.memory_archive_index import (
    MAX_ITEM_BYTES, build_archive_index, index_path, read_archive_page,
    verify_archive_index)
from engine.agents.memory_capacity import archive_month
from engine.agents.memory_ledger import MemoryLedger

SCOPE = dict(broker='deriv', product='options', contract_family='rise_fall',
             asset_class='synthetic_index', symbol='R_100', environment='demo',
             duration_s=120, granularity_s=60, provenance_class='demo_analysis')
OTHER = dict(SCOPE, symbol='R_50')
DAY = 1_700_006_400  # 2023-11-14 UTC


def _led(t):
    return MemoryLedger(sqlite3.connect(':memory:'), clock=lambda: t[0])


def _cap(led, t, op, ts, acct=None, scope=SCOPE, snap=None, ingest=None):
    t[0] = ingest if ingest is not None else ts
    led.capture_decision(operation_id=op, scope=dict(scope),
                         snapshot=snap or {'direction': 'CALL'}, votes=[],
                         decided_ts=ts)
    if acct:
        led.bind_operation_account(operation_id=op, account_ref=acct,
                                   environment='demo')


def _setup(tmp_path, n=45, **kw):
    t = [DAY]
    led = _led(t)
    for i in range(n):
        _cap(led, t, str(i), DAY + 10 * i, 'A' if i % 2 == 0 else 'B')
    t[0] = DAY + 10 ** 5
    a = archive_month(led, '2023-11', str(tmp_path / 'arch'))
    assert build_archive_index(led, a['archive_id'])['built']
    return led, a['archive_id'], t


def _all(led, aid, **kw):
    out, cur = [], None
    for _ in range(100):
        r = read_archive_page(led, aid, scope=SCOPE, as_of=DAY + 10 ** 6,
                              limit=kw.pop('limit', 7), cursor=cur, **kw)
        assert r['status'] in ('ok', 'partial_budget'), r
        out += r['items']
        cur = r['next_cursor']
        if cur is None or (r['status'] == 'ok' and not r['items']
                           and r.get('exhausted')):
            break
        if not r['items'] and r['status'] == 'ok':
            break
    return out


def test_paginacao_completa_por_conta_sem_duplicar_nem_perder(tmp_path):
    led, aid, _ = _setup(tmp_path)
    ia = [i['decision_id'] for i in _all(led, aid, account_ref='A')]
    ib = [i['decision_id'] for i in _all(led, aid, account_ref='B')]
    assert len(ia) == 23 and len(ib) == 22 and not set(ia) & set(ib)
    assert len(set(ia)) == len(ia)
    x = [i['decision_id'] for i in _all(led, aid, cross_account=True)]
    assert sorted(x) == sorted(ia + ib)


def test_ordem_captured_desc_e_receipt(tmp_path):
    led, aid, _ = _setup(tmp_path, n=10)
    r = read_archive_page(led, aid, scope=SCOPE, as_of=DAY + 10 ** 6, limit=5,
                          account_ref='A')
    caps = [i['captured_ts'] for i in r['items']]
    assert caps == sorted(caps, reverse=True) and len(caps) == 5
    rc = r['receipt']
    assert rc['count_status'] == 'unknown' and rc['eligible_count'] is None
    assert rc['partition'].startswith('acct:') and rc['partition'] != 'acct:*'
    assert [d['decision_id'] for d in rc['delivered']] == [
        i['decision_id'] for i in r['items']]


def test_legacy_e_binding_futuro_ficam_fora_contados(tmp_path):
    t = [DAY]
    led = _led(t)
    _cap(led, t, '1', DAY + 10, 'A')
    _cap(led, t, '2', DAY + 20, None)            # legacy
    _cap(led, t, '3', DAY + 30, None)
    t[0] = DAY + 5000
    led.bind_operation_account(operation_id='3', account_ref='A',
                               environment='demo')  # binding tardio
    t[0] = DAY + 10 ** 5
    aid = archive_month(led, '2023-11', str(tmp_path / 'a'))['archive_id']
    build_archive_index(led, aid)
    r = read_archive_page(led, aid, scope=SCOPE, as_of=DAY + 1000, limit=5,
                          account_ref='A')
    assert [i['operation_id'] for i in r['items']] == ['1']
    om = r['receipt']['omitted_by_reason']
    assert om == {'unbound': 1, 'binding_after_as_of': 1}
    r2 = read_archive_page(led, aid, scope=SCOPE, as_of=DAY + 10 ** 6, limit=5,
                           account_ref='A')
    assert len(r2['items']) == 2


def test_anti_futuro_captured_e_ingested(tmp_path):
    t = [DAY]
    led = _led(t)
    _cap(led, t, '1', DAY + 10, 'A')
    _cap(led, t, '2', DAY + 20, 'A', ingest=DAY + 9000)   # backdated
    t[0] = DAY + 10 ** 5
    aid = archive_month(led, '2023-11', str(tmp_path / 'a'))['archive_id']
    build_archive_index(led, aid)
    r = read_archive_page(led, aid, scope=SCOPE, as_of=DAY + 100, limit=5,
                          account_ref='A')
    assert len(r['items']) == 1


def test_cursor_adulterado_e_de_outra_consulta_falham_fechado(tmp_path):
    led, aid, _ = _setup(tmp_path)
    kw = dict(scope=SCOPE, as_of=DAY + 10 ** 6, limit=3)
    r = read_archive_page(led, aid, account_ref='A', **kw)
    cur = r['next_cursor']
    assert read_archive_page(led, aid, account_ref='A', cursor=cur,
                             **kw)['status'] == 'ok'
    bad = [
        read_archive_page(led, aid, account_ref='A', cursor=cur[:-2] + 'zz', **kw),
        read_archive_page(led, aid, account_ref='B', cursor=cur, **kw),
        read_archive_page(led, aid, cross_account=True, cursor=cur, **kw),
        read_archive_page(led, aid, account_ref='A', cursor=cur,
                          **{**kw, 'as_of': DAY + 10 ** 6 + 1}),
        read_archive_page(led, aid, account_ref='A', cursor=cur,
                          projection='decision', **kw),
        read_archive_page(led, aid, account_ref='A', cursor=cur,
                          **{**kw, 'scope': OTHER}),
        read_archive_page(led, aid, account_ref='A', cursor='lixo', **kw),
    ]
    assert all(b['status'] == 'cursor_invalid' and b['items'] == [] for b in bad)


def test_parametros_invalidos_e_sem_particao(tmp_path):
    led, aid, _ = _setup(tmp_path, n=3)
    kw = dict(scope=SCOPE, as_of=DAY + 10 ** 6)
    for lim in (0, 21, True, '5', None):
        with pytest.raises(ValueError):
            read_archive_page(led, aid, limit=lim, account_ref='A', **kw)
    with pytest.raises(ValueError, match='account_partition_required'):
        read_archive_page(led, aid, limit=5, **kw)
    with pytest.raises(ValueError):
        read_archive_page(led, aid, limit=5, account_ref='A',
                          cross_account=True, **kw)
    with pytest.raises(ValueError):
        read_archive_page(led, aid, limit=5, account_ref='A',
                          projection='x', **kw)


def test_integridade_hash_tamanho_symlink_e_indice_ausente(tmp_path):
    led, aid, _ = _setup(tmp_path, n=6)
    kw = dict(scope=SCOPE, as_of=DAY + 10 ** 6, limit=5, account_ref='A')
    path = led.conn.execute("SELECT path FROM memory_archives").fetchone()[0]
    assert verify_archive_index(led, aid)['ok']
    # adultera 1 byte, mesmo tamanho: linha entregue falha o sha
    raw = bytearray(open(path, 'rb').read())
    os.chmod(path, 0o600)
    i = raw.index(b'CALL')
    raw[i] = ord('X')
    open(path, 'wb').write(bytes(raw))
    r = read_archive_page(led, aid, **kw)
    assert r['status'] == 'unavailable' and r['items'] == []
    assert not verify_archive_index(led, aid)['ok']
    # tamanho diferente: índice incompleto
    open(path, 'ab').write(b'\n')
    assert read_archive_page(led, aid, **kw)['reason'] == 'index_incomplete'
    # índice ausente / symlink
    ip = index_path(path)
    os.rename(ip, ip + '.bak')
    assert read_archive_page(led, aid, **kw)['reason'] == 'index_missing'
    os.symlink(ip + '.bak', ip)
    assert read_archive_page(led, aid, **kw)['reason'] == 'index_missing'


def test_archive_nao_registrado_e_indice_unico(tmp_path):
    led, aid, _ = _setup(tmp_path, n=3)
    r = read_archive_page(led, 'nope', scope=SCOPE, as_of=DAY + 10 ** 6,
                          limit=5, account_ref='A')
    assert r['reason'] == 'archive_not_registered'
    assert build_archive_index(led, aid)['reason'] == 'index_exists'


def test_orcamento_de_varredura_nao_inventa_vazio_e_progride(tmp_path):
    t = [DAY]
    led = _led(t)
    for i in range(30):                      # tudo legacy para a conta A
        _cap(led, t, str(i), DAY + i, None)
    _cap(led, t, 'alvo', DAY - 100, 'A')     # o único elegível, o mais antigo
    t[0] = DAY + 10 ** 5
    aid = archive_month(led, '2023-11', str(tmp_path / 'a'))['archive_id']
    build_archive_index(led, aid)
    cur, got, pages = None, [], 0
    while pages < 20:
        r = read_archive_page(led, aid, scope=SCOPE, as_of=DAY + 10 ** 6,
                              limit=5, account_ref='A', max_scan=10, cursor=cur)
        pages += 1
        got += r['items']
        if r['status'] == 'ok' and r['next_cursor'] is None:
            break
        assert r['status'] in ('partial_budget', 'ok')
        cur = r['next_cursor']
        assert r['receipt']['scanned'] <= 10
    assert len(got) == 1 and pages > 1
    assert got[0]['operation_id'] == 'alvo'


def test_item_grande_vira_referencia_oversize(tmp_path):
    t = [DAY]
    led = _led(t)
    _cap(led, t, '1', DAY + 1, 'A', snap={'direction': 'CALL',
                                          'blob': 'x' * (MAX_ITEM_BYTES + 100)})
    _cap(led, t, '2', DAY + 2, 'A')
    t[0] = DAY + 10 ** 5
    aid = archive_month(led, '2023-11', str(tmp_path / 'a'))['archive_id']
    build_archive_index(led, aid)
    r = read_archive_page(led, aid, scope=SCOPE, as_of=DAY + 10 ** 6, limit=5,
                          account_ref='A', projection='decision')
    big = [i for i in r['items'] if i.get('oversize')]
    assert len(big) == 1 and 'payload' not in big[0] and big[0]['bytes'] > MAX_ITEM_BYTES
    assert len(r['items']) == 2


# ---- repros do dev A (sidecar adulterado, IO, corrupção) -----------------

def _sidecar(led):
    path = led.conn.execute("SELECT path FROM memory_archives").fetchone()[0]
    return sqlite3.connect(index_path(path))


def test_sidecar_operation_id_trocado_falha_fechado(tmp_path):
    t = [DAY]
    led = _led(t)
    _cap(led, t, '0', DAY + 10, 'A', snap={'direction': 'CALL', 'who': 'A'})
    _cap(led, t, '1', DAY + 20, 'B', snap={'direction': 'PUT', 'who': 'B'})
    t[0] = DAY + 10 ** 5
    aid = archive_month(led, '2023-11', str(tmp_path / 'a'))['archive_id']
    build_archive_index(led, aid)
    c = _sidecar(led)
    c.execute("UPDATE items SET operation_id='0' WHERE decision_id IN"
              " (SELECT decision_id FROM items WHERE operation_id='1')")
    c.commit()
    c.close()
    r = read_archive_page(led, aid, scope=SCOPE, as_of=DAY + 10 ** 6, limit=5,
                          account_ref='A', projection='decision')
    assert r['status'] == 'unavailable' and r['items'] == []
    assert r['reason'] == 'index_row_mismatch'
    assert verify_archive_index(led, aid)['reason'] == 'index_row_mismatch'


@pytest.mark.parametrize('col,val', [('captured_ts', DAY + 10),
                                     ('ingested_ts', DAY + 15),
                                     ('scope_key', None)])
def test_sidecar_backdate_ou_escopo_trocado_falha_fechado(tmp_path, col, val):
    t = [DAY]
    led = _led(t)
    if col == 'ingested_ts':
        _cap(led, t, '1', DAY + 10, None, ingest=DAY + 5000)  # ingerida tarde
    elif col == 'captured_ts':
        _cap(led, t, '1', DAY + 5000, None, ingest=DAY + 10)  # captured futuro
    else:
        _cap(led, t, '1', DAY + 10, None)
    t[0] = DAY + 20      # binding cedo: só a linha crua revela o backdate
    led.bind_operation_account(operation_id='1', account_ref='A',
                               environment='demo')
    t[0] = DAY + 10 ** 5
    aid = archive_month(led, '2023-11', str(tmp_path / 'a'))['archive_id']
    build_archive_index(led, aid)
    from engine.agents.memory_ledger import normalize_scope_key
    c = _sidecar(led)
    if col == 'scope_key':
        c.execute("UPDATE items SET scope_key=?", (normalize_scope_key(OTHER),))
        scope = OTHER
    else:
        c.execute(f"UPDATE items SET {col}=?", (val,))
        scope = SCOPE
    c.commit()
    c.close()
    r = read_archive_page(led, aid, scope=scope, as_of=DAY + 100, limit=5,
                          account_ref='A')
    assert r['items'] == [] and r['status'] == 'unavailable'
    assert not verify_archive_index(led, aid)['ok']


def test_digest_do_indice_autenticado_por_mac(tmp_path):
    led, aid, _ = _setup(tmp_path, n=4)
    c = _sidecar(led)
    c.execute("UPDATE meta SET v='00' WHERE k='digest'")
    c.commit()
    c.close()
    r = read_archive_page(led, aid, scope=SCOPE, as_of=DAY + 10 ** 6, limit=5,
                          account_ref='A')
    assert r['reason'] == 'index_mac_mismatch' and r['items'] == []


def test_tabela_items_removida_e_indice_corrompido_viram_unavailable(tmp_path):
    led, aid, _ = _setup(tmp_path, n=4)
    c = _sidecar(led)
    c.execute("DROP TABLE items")
    c.commit()
    c.close()
    kw = dict(scope=SCOPE, as_of=DAY + 10 ** 6, limit=5, account_ref='A')
    r = read_archive_page(led, aid, **kw)
    assert r['status'] == 'unavailable' and r['items'] == []
    assert verify_archive_index(led, aid)['ok'] is False
    led2, aid2, _ = _setup(tmp_path / 'b', n=4)
    path = led2.conn.execute("SELECT path FROM memory_archives").fetchone()[0]
    with open(index_path(path), 'wb') as fh:
        fh.write(b'nao e sqlite' * 50)
    r2 = read_archive_page(led2, aid2, **kw)
    assert r2['status'] == 'unavailable' and r2['items'] == []


def test_io_real_e_limitado_nao_so_a_saida(tmp_path):
    from engine.agents.memory_archive_index import MAX_IO_BYTES
    t = [DAY]
    led = _led(t)
    for i in range(20):
        _cap(led, t, str(i), DAY + i, 'A',
             snap={'direction': 'CALL', 'blob': 'y' * 13_000})
    t[0] = DAY + 10 ** 5
    aid = archive_month(led, '2023-11', str(tmp_path / 'a'))['archive_id']
    build_archive_index(led, aid)
    got, cur, pages, saw_page_bytes = [], None, 0, False
    while pages < 50:
        r = read_archive_page(led, aid, scope=SCOPE, as_of=DAY + 10 ** 6,
                              limit=20, account_ref='A', cursor=cur,
                              projection='decision')
        pages += 1
        assert r['receipt']['bytes_read'] <= MAX_IO_BYTES
        # IO monotônico: bytes lidos >= bytes entregues (nunca falsificado p/ baixo)
        assert r['receipt']['bytes_read'] >= sum(i['bytes'] for i in r['items'])
        assert r['receipt']['page_bytes'] <= 64 * 1024
        if r['receipt']['stop'] == 'page_bytes':   # leu a linha que não coube
            assert r['receipt']['bytes_read'] > sum(i['bytes'] for i in r['items'])
            saw_page_bytes = True
        got += r['items']
        cur = r['next_cursor']
        if cur is None:
            break
    assert saw_page_bytes
    assert len(got) == 20 and len({g['decision_id'] for g in got}) == 20
    assert pages > 1


def test_linha_acima_do_verificavel_e_omitida_e_oversize_media_e_ref(tmp_path):
    from engine.agents.memory_archive_index import MAX_VERIFY_LINE
    t = [DAY]
    led = _led(t)
    _cap(led, t, 'gigante', DAY + 1, 'A',
         snap={'direction': 'CALL', 'b': 'z' * (MAX_VERIFY_LINE + 10)})
    _cap(led, t, 'medio', DAY + 2, 'A',
         snap={'direction': 'CALL', 'b': 'z' * (MAX_ITEM_BYTES + 10)})
    t[0] = DAY + 10 ** 5
    aid = archive_month(led, '2023-11', str(tmp_path / 'a'))['archive_id']
    build_archive_index(led, aid)
    r = read_archive_page(led, aid, scope=SCOPE, as_of=DAY + 10 ** 6, limit=5,
                          account_ref='A', projection='decision')
    assert [i['operation_id'] for i in r['items']] == ['medio']
    assert r['items'][0]['oversize'] and 'payload' not in r['items'][0]
    assert r['receipt']['omitted_by_reason'] == {'oversize_unverifiable': 1}


def test_votos_nunca_entram_na_pagina(tmp_path):
    t = [DAY]
    led = _led(t)
    t[0] = DAY + 10
    led.capture_decision(operation_id='1', scope=dict(SCOPE),
                         snapshot={'direction': 'CALL'}, votes=[
                             {'agent_id': 'a', 'approve': True,
                              'confidence': 0.5, 'rationale': 'x',
                              'round_id': 0, 'shadow': False}],
                         decided_ts=DAY + 10)
    led.bind_operation_account(operation_id='1', account_ref='A',
                               environment='demo')
    t[0] = DAY + 10 ** 5
    aid = archive_month(led, '2023-11', str(tmp_path / 'a'))['archive_id']
    build_archive_index(led, aid)
    for proj in ('ref', 'decision'):
        r = read_archive_page(led, aid, scope=SCOPE, as_of=DAY + 10 ** 6,
                              limit=5, account_ref='A', projection=proj)
        it = r['items'][0]
        assert 'votes' not in it and 'votes_count' not in it
        assert r['receipt']['votes'] == 'excluded_no_ingested_ts'


def test_orcamento_sql_estoura_sem_excecao_nem_vazio_falso(tmp_path):
    led, aid, _ = _setup(tmp_path, n=30)
    r = read_archive_page(led, aid, scope=SCOPE, as_of=DAY + 10 ** 6, limit=5,
                          account_ref='A', max_vm_steps=1)
    assert r['status'] == 'partial_budget'
    assert r['receipt']['omitted_by_reason'].get('sql_budget') == 1
    assert r['items'] == []
    assert r['resumable'] is False and r['reason'] == 'budget_no_progress'
    assert r['next_cursor'] is None and r['exhausted'] is False
