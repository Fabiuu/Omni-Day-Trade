"""update1 (hotfix 4 / incidente registrado): scripts/resolve_reserva_orfa.py
resolve a reserva ORFA (state='intent', contract NULL) SO com prova
local completa - linha do gate '<motivo>_sem_resolucao' presente E
nenhum dispatch_validated no ciclo - pela MESMA transacao exata do
corte/dry (persist_demo_corte_no_buy). Sem prova: nada escrito.
Idempotente.
"""
import json
import sqlite3

import pytest

from engine.application.forex_demo_reservation import prepare_demo_reservation
from scripts.resolve_reserva_orfa import main, resolve
from test_forex_demo_reservation import setup
from test_forex_persistent_reservation import persistent

CICLO = 'frxEURUSD:1795089600'


async def _reservado(tmp_path):
    args, con, h, port, kwargs = setup(tmp_path)
    kwargs = persistent(kwargs)
    await port.connect_and_verify()
    await prepare_demo_reservation(**kwargs)
    await port.close()
    key = con.execute('SELECT idempotency_key FROM order_intents').fetchone()[0]
    con.close()
    return tmp_path / 'local.sqlite', key


def _log(tmp_path, linhas):
    p = tmp_path / 'cycle-log.jsonl'
    p.write_text('\n'.join(json.dumps(d) for d in linhas) + '\n',
                 encoding='utf-8')
    return p


def _estado(db, key):
    conn = sqlite3.connect('file:%s?mode=ro' % db, uri=True)
    try:
        return conn.execute(
            'SELECT state, contract_id FROM order_intents'
            ' WHERE idempotency_key=?', (key,)).fetchone()
    finally:
        conn.close()


@pytest.mark.asyncio
async def test_resolve_com_prova_e_idempotente(tmp_path):
    db, key = await _reservado(tmp_path)
    log = _log(tmp_path, [
        {'cycle_id': CICLO, 'gate_reason': 'pausa_normal_sem_resolucao',
         'approved': False}])
    assert resolve(db, key, CICLO, log) == ('resolved_no_buy', None)
    assert _estado(db, key) == ('resolved_no_buy', None)
    # idempotente: segunda passada nao escreve nem falha
    assert resolve(db, key, CICLO, log) == ('ja_resolvido', None)
    assert main(['--db', str(db), '--resolve', '--key', key,
                 '--cycle-id', CICLO, '--cycle-log', str(log)]) == 0


@pytest.mark.asyncio
async def test_dispatch_presente_nunca_resolve(tmp_path):
    db, key = await _reservado(tmp_path)
    log = _log(tmp_path, [
        {'cycle_id': CICLO, 'gate_reason': 'pausa_normal_sem_resolucao'},
        {'cycle_id': CICLO, 'gate_reason': 'dispatch_validated'}])
    status, motivo = resolve(db, key, CICLO, log)
    assert status == 'erro' and motivo == 'dispatch_validated_presente_no_ciclo'
    assert _estado(db, key) == ('intent', None)


@pytest.mark.asyncio
async def test_sem_linha_do_gate_nunca_resolve(tmp_path):
    db, key = await _reservado(tmp_path)
    log = _log(tmp_path, [
        {'cycle_id': CICLO, 'gate_reason': 'quote_ok'}])
    status, motivo = resolve(db, key, CICLO, log)
    assert status == 'erro' and motivo == 'linha_do_gate_ausente_no_ciclo'
    assert _estado(db, key) == ('intent', None)


@pytest.mark.asyncio
async def test_list_e_fluxo_main(tmp_path):
    db, key = await _reservado(tmp_path)
    assert main(['--db', str(db), '--list']) == 0
    log = _log(tmp_path, [
        {'cycle_id': CICLO, 'gate_reason': 'pausa_normal_sem_resolucao'}])
    assert main(['--db', str(db), '--resolve', '--key', key,
                 '--cycle-id', CICLO, '--cycle-log', str(log)]) == 0
    assert _estado(db, key) == ('resolved_no_buy', None)
