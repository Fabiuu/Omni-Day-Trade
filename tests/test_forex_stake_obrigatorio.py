import sqlite3
from decimal import Decimal

import pytest

import engine.application.forex_demo_dispatch_ledger as ledger
import engine.application.forex_decision_quote as quote
from engine.application.forex_demo_dispatch_ledger import stake_gravado
from engine.risk.forex_stake_cfg import parse_stake_usd
from engine.risk.stake_regra import stake_valido, usd_positivo
from scripts.aceite_1_live_demo import _persist_decision
from scripts.resolve_reserva_orfa import resolve
from test_update1_resolve_reserva_orfa import CICLO, _log, _reservado
from test_v22x37b_escopo_reserva import _conn


def test_stake_valido_por_valor():
    for valor in (Decimal('2.35'), Decimal('2.350'), Decimal('0.01'),
                  Decimal('1')):
        assert stake_valido(valor) is True
    for valor in (Decimal('2.351'), Decimal('0'), Decimal('-1'),
                  Decimal('NaN'), Decimal('Infinity'), Decimal('1E+30'),
                  2.35, '2.35', None):
        assert stake_valido(valor) is False


def test_usd_positivo():
    assert usd_positivo(Decimal('0.01')) is True
    assert usd_positivo(Decimal('2.350')) is True
    for valor in (Decimal('0'), Decimal('-1'), Decimal('NaN'),
                  Decimal('Infinity'), 1.0, '1', None):
        assert usd_positivo(valor) is False


def test_cfg_mensagens_de_valor():
    with pytest.raises(ValueError, match='valor deve ser maior que zero'):
        parse_stake_usd('0')
    # A regex recusa 'NaN' antes da regra de valor.
    with pytest.raises(ValueError, match="até 2 casas"):
        parse_stake_usd('NaN')


def test_cfg_formato_digitado_vs_stake_valido_valor():
    # cfg = so FORMATO do texto digitado; VALOR = stake_regra (stake_valido).
    with pytest.raises(ValueError):
        parse_stake_usd('2.350')
    assert stake_valido(Decimal('2.350')) is True
    assert stake_gravado((0, 0, 0, 0, 0, 0, 0, 0, Decimal('2.350'))) == Decimal('2.350')
    assert parse_stake_usd('2.50') == Decimal('2.50')
    assert parse_stake_usd('2.5') == Decimal('2.5')
    for texto in ('2.351', '0', 'abc'):
        with pytest.raises(ValueError):
            parse_stake_usd(texto)


def test_omitido_e_typeerror():
    with pytest.raises(TypeError):
        ledger.ReservedDemoIntent('k', 's', 'p', 'frxEURUSD', (), 1)
    with pytest.raises(TypeError):
        ledger.snapshot_reserved_demo_intent(
            None, context=None, symbol='x', decision_row=(),
            proposal_id='p', now_ms=1)
    with pytest.raises(TypeError):
        quote._decision(None, 1)
    with pytest.raises(TypeError):
        quote.prepare_decision_quote()


@pytest.mark.parametrize('gravado,esperado', [
    (2.35, Decimal('2.35')),
    ('2.350', Decimal('2.350')),
])
def test_stake_gravado_caminho_real_sqlite(gravado, esperado):
    conn = _conn()
    _, did = _persist_decision(
        conn, symbol='frxAUDCHF', direction='CALL', payout=1.9,
        epoch=1795613340, now_ms=1795613340000, quorum='nao',
        desempate='confianca', stake_usd=Decimal('1'))
    conn.execute('UPDATE decisions SET stake=? WHERE id=?', (gravado, did))
    row = conn.execute(
        'SELECT d.id,d.signal_id,s.symbol,s.epoch,d.direction,d.payout,'
        'd.duration_s,d.approved,d.stake FROM decisions d JOIN signals s '
        'ON s.id=d.signal_id WHERE d.id=?', (did,)).fetchone()
    assert stake_gravado(row) == esperado


@pytest.mark.parametrize('gravado', [2.351, 0, 'NaN', None])
def test_stake_gravado_invalido_caminho_real_sqlite(gravado):
    conn = _conn()
    _, did = _persist_decision(
        conn, symbol='frxAUDCHF', direction='CALL', payout=1.9,
        epoch=1795613340, now_ms=1795613340000, quorum='nao',
        desempate='confianca', stake_usd=Decimal('1'))
    conn.execute('UPDATE decisions SET stake=? WHERE id=?', (gravado, did))
    row = conn.execute(
        'SELECT d.id,d.signal_id,s.symbol,s.epoch,d.direction,d.payout,'
        'd.duration_s,d.approved,d.stake FROM decisions d JOIN signals s '
        'ON s.id=d.signal_id WHERE d.id=?', (did,)).fetchone()
    with pytest.raises(ValueError, match='invalid_stake'):
        stake_gravado(row)


@pytest.mark.asyncio
@pytest.mark.parametrize('stake,ask,esperado', [
    (2.35, 2.35, ('resolved_no_buy', None)),
    (2.35, 2.36, ('erro', 'stake_diverge_ask_price')),
    (0, 0, ('erro', 'stake_invalido')),
    ('NaN', 2.35, ('erro', 'stake_invalido')),
    (2.351, 2.35, ('erro', 'stake_invalido')),
])
async def test_resolve_stake_obrigatorio(tmp_path, stake, ask, esperado):
    db, key = await _reservado(tmp_path)
    log = _log(tmp_path, [
        {'cycle_id': CICLO,
         'gate_reason': 'pausa_normal_sem_resolucao',
         'approved': False}])
    conn = sqlite3.connect(db)
    try:
        conn.execute('UPDATE decisions SET stake=?', (stake,))
        conn.execute(
            'UPDATE order_intents SET ask_price=? WHERE idempotency_key=?',
            (ask, key))
        conn.commit()
    finally:
        conn.close()
    assert resolve(db, key, CICLO, log) == esperado
    if esperado[0] == 'erro':
        conn = sqlite3.connect('file:%s?mode=ro' % db, uri=True)
        try:
            estado = conn.execute(
                'SELECT state, contract_id FROM order_intents'
                ' WHERE idempotency_key=?', (key,)).fetchone()
        finally:
            conn.close()
        assert estado == ('intent', None)
