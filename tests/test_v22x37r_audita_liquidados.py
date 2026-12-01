import json
import sqlite3

from scripts import audita_liquidados_readonly as a


def _mk(tmp_path, ops_profit=0.9, db_profit=0.9):
    db = tmp_path / 'd' / 'run.sqlite'
    db.parent.mkdir()
    c = sqlite3.connect(str(db))
    c.execute('CREATE TABLE order_intents (contract_id, state, '
              'settle_status, settle_profit)')
    c.execute("INSERT INTO order_intents VALUES ('804','settled','won',?)",
              (db_profit,))
    c.commit()
    c.close()
    w = tmp_path / 'w'
    (w / 'ops' / 'DEMO').mkdir(parents=True)
    (w / 'ops' / 'DEMO' / 'x.json').write_text(json.dumps(
        dict(operation_id='op:804', result='win', profit=ops_profit)))
    return db, w


def test_ok_e_nao_escreve_no_banco(tmp_path):
    db, w = _mk(tmp_path)
    antes = db.read_bytes()
    dj = tmp_path / 'dj.json'
    dj.write_text(json.dumps(dict(profit_table=dict(transactions=[
        dict(contract_id=804, buy_price=1, sell_price=1.9)]))))
    out = tmp_path / 'out.json'
    assert a.main(['--db', str(db), '--work-root', str(w),
                   '--deriv-json', str(dj), '--out', str(out)]) == 0
    assert db.read_bytes() == antes
    assert json.loads(out.read_text())['ok'] is True


def test_divergencia_banco_ops_e_deriv(tmp_path):
    db, w = _mk(tmp_path, ops_profit=-1.0)
    dj = tmp_path / 'dj.json'
    dj.write_text(json.dumps([
        dict(contract_id=804, buy_price=1, sell_price=1.9),
        dict(contract_id=999, buy_price=1, sell_price=0)]))
    rel = a.auditar(db, w, dj)
    motivos = {d['contract_id']: d['motivos'] for d in rel['divergencias']}
    assert 'banco_diverge_de_ops' in motivos['804']
    assert 'ops_diverge_da_deriv' in motivos['804']
    assert 'ausente_no_banco' in motivos['999']
    assert 'ausente_em_ops' in motivos['999']


def test_saida_dentro_do_work_root_recusada(tmp_path):
    db, w = _mk(tmp_path)
    assert a.main(['--db', str(db), '--work-root', str(w),
                   '--out', str(w / 'o.json')]) == 2


def test_ops_em_lista_audit_de_feed_e_item_malformado(tmp_path):
    db, w = _mk(tmp_path)
    d = w / 'ops'
    (d / 'feed-reconnect-audit.json').write_text(json.dumps(
        [dict(evento='reconnect'), 'x', 3]))
    (d / 'lista-ops.json').write_text(json.dumps(
        [dict(operation_id='op:805', result='win', profit=0.9), 7,
         dict(operation_id=None)]))
    (d / 'quebrado.json').write_text('{nao e json')
    rel = a.auditar(db, w)
    assert [i['arq'] for i in rel['ignorados']] == [
        'feed-reconnect-audit.json']
    assert rel['ignorados'][0]['motivo'] == 'ignorado_nao_operacao'
    assert rel['ilegiveis'][0]['motivo'] == 'ops_ilegivel'
    assert rel['total_ops'] == 2
    motivos = {x['contract_id']: x['motivos'] for x in rel['divergencias']}
    assert 'ausente_no_banco' in motivos['805']
    assert rel['ok'] is False
