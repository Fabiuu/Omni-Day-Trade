from decimal import Decimal
import sqlite3
import pytest
from engine.application.forex_decision_quote import _decision, prepare_decision_quote, QuotePreparationError
from test_forex_decision_quote import database
from test_deriv_new_demo_readonly import Harness
from test_forex_decision_evidence import fixture as evidence_fixture
from engine.application.forex_decision_evidence import bind_decision_evidence
from engine.application.forex_demo_reservation import prepare_demo_reservation
from engine.risk.manager import RiskManager, RiskLimits
from engine.risk.forex_stake_cfg import cfg_do_env
from engine.execution.executor import install_intent_schema
from engine.risk.forex_control import install_control
from engine.risk.forex_streak import install_streak
from test_deriv_new_demo_readonly import Harness






def test_quote_decision_stake_scope():
    con = database()
    con.execute('UPDATE decisions SET stake=2.35 WHERE id=1')
    with pytest.raises(QuotePreparationError, match='persisted_decision_not_demo_quote_scope'):
        _decision(con, 1, stake_usd=Decimal('1'))
    assert _decision(con, 1, stake_usd=Decimal('2.35'))[0] == 1
    con.close()


@pytest.mark.asyncio
async def test_quote_proposal_stake_scope():
    con = database()
    con.execute('UPDATE decisions SET stake=2.35 WHERE id=1')
    h = Harness(); port = h.adapter(); await port.connect_and_verify()
    async def proposal(**kwargs):
        return dict(ask_price='2.35', can_buy=False, environment='demo',
                    symbol=kwargs['symbol'], direction=kwargs['direction'], duration_s=900)
    port.proposal = proposal
    try:
        with pytest.raises(QuotePreparationError, match='persisted_decision_not_demo_quote_scope'):
            await prepare_decision_quote(enabled=True, conn=con, decision_id=1, quote_port=port,
                                         stake_usd=Decimal('1'))
        result = await prepare_decision_quote(enabled=True, conn=con, decision_id=1, quote_port=port,
                                              stake_usd=Decimal('2.35'))
        assert result['status'] == 'quote_only_prepared' and result['stake'] == '2.35'
        async def wrong_proposal(**kwargs):
            return dict(ask_price='1', can_buy=False, environment='demo',
                        symbol=kwargs['symbol'], direction=kwargs['direction'], duration_s=900)
        port.proposal = wrong_proposal
        with pytest.raises(QuotePreparationError, match='quote_scope_mismatch'):
            await prepare_decision_quote(enabled=True, conn=con, decision_id=1, quote_port=port,
                                         stake_usd=Decimal('2.35'))
    finally:
        await port.close(); con.close()




def test_evidence_passa_stake_explicito_ao_select(monkeypatch):
    args = evidence_fixture()
    args['conn'].execute('UPDATE decisions SET stake=2.35 WHERE id=1')
    args['stake_usd'] = Decimal('2.35')
    import engine.application.forex_decision_evidence as module
    original = module.select
    seen = []

    def recorder(records, **k):
        seen.append(k.get('trusted_stake'))
        return original(records, **k)

    monkeypatch.setattr(module, 'select', recorder)
    bind_decision_evidence(**args)
    assert seen == [Decimal('2.35')]
    args['conn'].close()


@pytest.mark.parametrize('stake', [
    pytest.param(Decimal('0'), id='zero'),
    pytest.param(Decimal('-1'), id='neg_1'),
    pytest.param(Decimal('-0.01'), id='neg_0_01'),
    pytest.param(Decimal('NaN'), id='nan'),
    pytest.param(Decimal('Infinity'), id='inf'),
    pytest.param(Decimal('-Infinity'), id='neg_inf'),
])
def test_valid_stake_recusa_zero_negativo_nan_e_infinito(stake):
    from engine.application.forex_decision_quote import _valid_stake
    with pytest.raises(QuotePreparationError, match='invalid_stake'):
        _valid_stake(stake)


@pytest.mark.parametrize('stake', [
    pytest.param(1, id='int_1'),
    pytest.param(1.0, id='float_1_0'),
    pytest.param(2.35, id='float_2_35'),
    pytest.param('2.35', id='str_2_35'),
    pytest.param(None, id='none'),
])
def test_valid_stake_recusa_tipo_nao_decimal(stake):
    from engine.application.forex_decision_quote import _valid_stake
    with pytest.raises(QuotePreparationError, match='invalid_stake'):
        _valid_stake(stake)


@pytest.mark.parametrize('stake', [
    pytest.param(Decimal('0.01'), id='decimal_0_01'),
    pytest.param(Decimal('1'), id='decimal_1'),
    pytest.param(Decimal('2.35'), id='decimal_2_35'),
])
def test_valid_stake_aceita_decimal_positivo_finito(stake):
    from engine.application.forex_decision_quote import _valid_stake
    assert _valid_stake(stake) is None


def test_evidence_binds_explicit_stake():
    args = evidence_fixture()
    args['conn'].execute('UPDATE decisions SET stake=2.35 WHERE id=1')
    args['stake_usd'] = Decimal('2.35')
    bound = bind_decision_evidence(**args)
    assert bound.decision_id == 1
    args['conn'].close()


@pytest.mark.parametrize('stake', [2.35, '2.35', 1.0, Decimal('0')])
def test_evidence_rejects_invalid_stake_type_or_value(stake):
    args = evidence_fixture(); args['stake_usd'] = stake
    with pytest.raises(ValueError, match='invalid_stake'):
        bind_decision_evidence(**args)
    args['conn'].close()


@pytest.mark.parametrize('stake', [
    pytest.param(Decimal('-1'), id='neg_1'),
    pytest.param(Decimal('-0.01'), id='neg_0_01'),
    pytest.param(Decimal('NaN'), id='nan'),
    pytest.param(Decimal('Infinity'), id='inf'),
    pytest.param(Decimal('-Infinity'), id='neg_inf'),
])
def test_evidence_rejects_negative_nan_and_infinite_stake(stake):
    args = evidence_fixture(); args['stake_usd'] = stake
    with pytest.raises(ValueError, match='invalid_stake'):
        bind_decision_evidence(**args)
    args['conn'].close()


@pytest.mark.asyncio
async def test_reservation_uses_risk_config_stake(tmp_path):
    args = evidence_fixture(); source = args.pop('conn')
    con = sqlite3.connect(tmp_path / 'stake.sqlite', isolation_level=None)
    source.backup(con); source.close()
    con.execute('UPDATE decisions SET stake=2.35 WHERE id=1')
    install_intent_schema(con); install_control(con, 'stake-session', 1795089599000); install_streak(con, 'stake-session')
    h = Harness(); port = h.adapter(); await port.connect_and_verify()
    risk = RiskManager(RiskLimits(), allow_fixture_no_intent_conn=True,
        forex_cfg=cfg_do_env({'ODT_FOREX_STAKE_USD': '2.35'}))
    try:
        result = await prepare_demo_reservation(enabled=True, conn=con, quote_port=port,
            risk=risk, evidence_provider=lambda: dict(args), local_key=b'x'*32,
            session_start_ms=1795089599000, control_session_id='stake-session')
        assert result['status'] == 'local_intent_reserved_no_dispatch'
        assert con.execute('SELECT stake FROM decisions WHERE id=1').fetchone() == (2.35,)
        assert con.execute('SELECT ask_price FROM order_intents').fetchone() == (2.35,)
    finally:
        await port.close(); con.close()
