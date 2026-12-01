"""ACK duravel do espelho JSON por operacao na outbox canonica (SQLite e verdade)."""
import sqlite3

import pytest

from engine.application.forex_demo_terminal import (
    ACK_ATENCAO_S, ACK_FALHA_S, ack_estado, ack_pendentes,
    apply_demo_profit_table, reconcilia_acks, registra_ack_espelho)
from engine.storage.forex_operation_json import load_operation, save_operation
from test_forex_demo_terminal import terminal


def _loja(tmp_path):
    def carrega(opid):
        return load_operation(tmp_path / 'ops', conta='DEMO', operation_id=opid)

    def salva(rec):
        save_operation(tmp_path / 'ops', rec)
    return carrega, salva


async def _com_outbox(tmp_path):
    con, ctx, binding, kw = await terminal(tmp_path)
    apply_demo_profit_table(**kw)
    return con, binding, kw


@pytest.mark.asyncio
async def test_pendente_ate_o_ack_e_idempotente_no_reenvio(tmp_path):
    con, binding, kw = await _com_outbox(tmp_path)
    assert len(ack_pendentes(con)) == 1
    carrega, salva = _loja(tmp_path)
    assert reconcilia_acks(con, carrega=carrega, salva=salva) == dict(registrados=1, pendentes=0)
    # reenvio duplicado: mesmo terminal aplicado de novo e mesmo drain de novo
    assert apply_demo_profit_table(**kw)['replay'] is True
    assert reconcilia_acks(con, carrega=carrega, salva=salva) == dict(registrados=0, pendentes=0)
    assert con.execute('SELECT count(*) FROM forex_demo_terminal_outbox').fetchone()[0] == 1
    assert con.execute('SELECT count(*) FROM forex_demo_json_ack').fetchone()[0] == 1
    assert len(list((tmp_path / 'ops' / 'DEMO').glob('*.json'))) == 1
    assert ack_pendentes(con) == []


@pytest.mark.asyncio
async def test_espelho_que_falha_fica_pendente_e_nunca_vira_ack(tmp_path):
    con, binding, kw = await _com_outbox(tmp_path)
    carrega, _ = _loja(tmp_path)

    def salva_falha(rec):
        raise OSError('disco cheio')
    assert reconcilia_acks(con, carrega=carrega, salva=salva_falha) == dict(registrados=0, pendentes=1)
    assert con.execute('SELECT count(*) FROM forex_demo_json_ack').fetchone()[0] == 0
    _, salva = _loja(tmp_path)
    assert reconcilia_acks(con, carrega=carrega, salva=salva)['registrados'] == 1


@pytest.mark.asyncio
async def test_ack_registra_o_espelho_ja_existente_sem_reescrever(tmp_path):
    con, binding, kw = await _com_outbox(tmp_path)
    carrega, salva = _loja(tmp_path)
    reconcilia_acks(con, carrega=carrega, salva=salva)
    rec = carrega('op:804')
    assert registra_ack_espelho(con, binding.key, rec) == 'ja_registrado'
    outro = dict(rec, profit=rec['profit'] + 1)
    with pytest.raises(ValueError, match='terminal_json_ack_conflict'):
        registra_ack_espelho(con, binding.key, outro)


@pytest.mark.asyncio
async def test_ack_sem_linha_da_outbox_e_impossivel_e_outbox_com_ack_nao_apaga(tmp_path):
    con, binding, kw = await _com_outbox(tmp_path)
    carrega, salva = _loja(tmp_path)
    with pytest.raises(sqlite3.IntegrityError, match='ack_sem_linha_da_outbox'):
        con.execute("INSERT INTO forex_demo_json_ack VALUES('inexistente','d','op:1','r')")
    with pytest.raises(ValueError, match='ack_sem_linha_da_outbox'):
        registra_ack_espelho(con, 'inexistente', dict(operation_id='op:804'))
    reconcilia_acks(con, carrega=carrega, salva=salva)
    with pytest.raises(sqlite3.IntegrityError, match='outbox_com_ack_nao_apaga'):
        con.execute('DELETE FROM forex_demo_terminal_outbox')
    with pytest.raises(sqlite3.IntegrityError, match='ack_imutavel'):
        con.execute("UPDATE forex_demo_json_ack SET record_digest='x'")


@pytest.mark.asyncio
async def test_operation_id_precisa_ser_op_do_contrato(tmp_path):
    con, binding, kw = await _com_outbox(tmp_path)
    with pytest.raises(ValueError, match='ack_operation_id_divergente'):
        registra_ack_espelho(con, binding.key, dict(operation_id='op:999'))


@pytest.mark.asyncio
async def test_estado_ok_atencao_falha_por_idade_do_pendente(tmp_path):
    con, binding, kw = await _com_outbox(tmp_path)
    (desde,) = con.execute('SELECT settle_epoch FROM order_intents WHERE idempotency_key=?', (binding.key,)).fetchone()
    assert ack_estado(con, desde + 10)['estado'] == 'OK'
    assert ack_estado(con, desde + ACK_ATENCAO_S + 1) == dict(pendentes=1, desde=desde, estado='ATENCAO')
    assert ack_estado(con, desde + ACK_FALHA_S + 1)['estado'] == 'FALHA'
    carrega, salva = _loja(tmp_path)
    reconcilia_acks(con, carrega=carrega, salva=salva)
    assert ack_estado(con, desde + ACK_FALHA_S + 1) == dict(pendentes=0, desde=None, estado='OK')


def test_limiares_do_dono():
    assert ACK_ATENCAO_S == 300.0 and ACK_FALHA_S == 1800.0


def test_saude_ack_ok_atencao_falha_pelo_escritor_do_runner(tmp_path):
    import scripts.aceite_1_live_demo as ac
    from engine.data import saude_fontes as sf
    T = 1_800_000_000
    ac._ack_saude_registra(sf, tmp_path, None, T)
    assert sf.avalia(tmp_path, ('ack_espelho',), agora=T + 5)['ack_espelho']['estado'] == 'OK'
    ac._ack_saude_registra(sf, tmp_path, T, T + 120)            # pendente ha 2 min
    assert sf.avalia(tmp_path, ('ack_espelho',), agora=T + 120)['ack_espelho']['estado'] == 'OK'
    ac._ack_saude_registra(sf, tmp_path, T, T + 400)            # > 5 min
    assert sf.avalia(tmp_path, ('ack_espelho',), agora=T + 400)['ack_espelho']['estado'] == 'ATENCAO'
    ac._ack_saude_registra(sf, tmp_path, T, T + 1700)
    assert sf.avalia(tmp_path, ('ack_espelho',), agora=T + 1700)['ack_espelho']['estado'] == 'ATENCAO'
    assert sf.avalia(tmp_path, ('ack_espelho',), agora=T + 1801)['ack_espelho']['estado'] == 'FALHA'  # > 30 min
    ac._ack_saude_registra(sf, tmp_path, None, T + 1900)        # ACK registrado: limpa
    assert sf.avalia(tmp_path, ('ack_espelho',), agora=T + 1901)['ack_espelho']['estado'] == 'OK'


def test_loop_so_escreve_a_fonte_depois_do_reconcile_da_raiz(tmp_path):
    import scripts.aceite_1_live_demo as ac
    assert str(tmp_path) not in ac._ACK_ESTADO['raizes']


@pytest.mark.asyncio
@pytest.mark.parametrize('modo', ['outbox', 'ledger', 'arquivo', 'escrita'])
async def test_adulteracao_ou_falha_de_escrita_nunca_gera_ack(tmp_path, modo):
    import json
    con, binding, kw = await _com_outbox(tmp_path)
    carrega, salva = _loja(tmp_path)
    if modo == 'outbox':
        d = json.loads(con.execute('SELECT payload FROM forex_demo_terminal_outbox').fetchone()[0])
        d['settlement']['profit'] = '9'
        con.execute('UPDATE forex_demo_terminal_outbox SET payload=?', (json.dumps(d),))
    elif modo == 'ledger':
        con.execute("UPDATE order_intents SET settle_profit='9'")
    elif modo == 'arquivo':
        salva(dict(schema_version=1, operation_id='op:804', conta='DEMO', symbol=binding.symbol,
                   direction=json.loads(con.execute('SELECT payload FROM forex_demo_terminal_outbox').fetchone()[0])['direction'],
                   decided_at=1, result='win', profit=9.0, confidence=None,
                   provenance='demo_verified', code_hash='a' * 40))
    else:
        def salva(rec):
            raise OSError('x')
    r = reconcilia_acks(con, carrega=carrega, salva=salva)
    assert r['registrados'] == 0 and r['pendentes'] == 1
    assert con.execute('SELECT count(*) FROM forex_demo_json_ack').fetchone()[0] == 0
