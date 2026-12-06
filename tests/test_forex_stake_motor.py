from decimal import Decimal

import pytest

from engine.execution.executor import _tx
from engine.risk.forex_control import install_control, observe_net
from test_forex_session_net_risk import risk
from test_invalid_settlement_cura import _seed, conn  # noqa: F401


PAIRS = {'frxEURUSD': 'eur', 'frxGBPUSD': 'gbp', 'frxUSDJPY': 'jpy'}


def test_check_forex_session_aceita_stake_decimal_e_limite_manual():
    r = risk()
    assert r.check_forex_session(
        net_pnl_usd=Decimal('-500'), reserved_count=0,
        stake_usd=Decimal('2.35'), limite_perda_sessao_usd=None,
    ) == (True, [])
    assert r.check_forex_session(
        net_pnl_usd=Decimal('-10'), reserved_count=0,
        stake_usd=Decimal('2.35'), limite_perda_sessao_usd=Decimal('10'),
    ) == (False, ['forex_session_net_loss_limit', 'forex_session_reserved_exposure'])
    assert r.check_forex_session(
        net_pnl_usd=Decimal('-7.65'), reserved_count=0,
        stake_usd=Decimal('2.35'), limite_perda_sessao_usd=Decimal('10'),
    ) == (True, [])


def test_check_forex_session_reserva_usa_stake_configurada():
    r = risk()
    _, reasons = r.check_forex_session(
        net_pnl_usd=Decimal('0'), reserved_count=9,
        stake_usd=Decimal('2.35'), limite_perda_sessao_usd=Decimal('10'),
    )
    assert reasons == ['forex_session_reserved_exposure']
    _, reasons = r.check_forex_session(
        net_pnl_usd=Decimal('0'), reserved_count=2,
        stake_usd=Decimal('2.35'), limite_perda_sessao_usd=Decimal('6'),
    )
    assert reasons == ['forex_session_reserved_exposure']
    assert r.check_forex_session(
        net_pnl_usd=Decimal('0'), reserved_count=9,
        stake_usd=Decimal('1'), limite_perda_sessao_usd=Decimal('10'),
    ) == (True, [])


def test_forex_intent_exposure_usa_stake_configurada(conn):
    _seed(conn, 'stake-decimal', 'intent', 2000, ask=2.35)
    conn.execute('BEGIN IMMEDIATE')
    result = risk().forex_intent_exposure(
        conn, pair_scopes=PAIRS, session_start_ms=1000, day_start_ms=1000,
        stake_usd=Decimal('2.35'),
    )
    assert result['reserved_count'] == 1


def test_forex_intent_exposure_rejeita_ask_divergente_da_stake(conn):
    _seed(conn, 'stake-mismatch', 'intent', 2000, ask=1)
    conn.execute('BEGIN IMMEDIATE')
    with pytest.raises(ValueError, match='invalid_fixed_stake'):
        risk().forex_intent_exposure(
            conn, pair_scopes=PAIRS, session_start_ms=1000, day_start_ms=1000,
            stake_usd=Decimal('2.35'),
        )


@pytest.mark.parametrize(('net', 'latched'), [('-500', False), ('-10', True), ('-9.99', False)])
def test_observe_net_limite_diario_configuravel(conn, net, latched):
    install_control(conn, 's', 1000)
    with _tx(conn):
        state = observe_net(
            conn, 's', 1000, Decimal(net),
            limite_perda_diaria_usd=(None if net == '-500' else Decimal('10')),
        )
    assert state['loss_latched'] is latched


def test_build_directional_vote_aceita_e_registra_stake_decimal():
    from engine.agents import directional_contract as d
    from test_directional_contract import record, scope

    records = {'favor': record('CALL')}
    envelope = d.build_directional_vote(
        records, trusted_scope=scope(),
        eligible_symbols=frozenset(('frxEURUSD',)),
        received_mono={'favor': 99}, now_mono=100,
        profile='forex_v1', trusted_stake=Decimal('2.35'),
    )
    assert envelope.stake == Decimal('2.35')


@pytest.mark.parametrize('stake', [0, Decimal('-1')])
def test_build_directional_vote_recusa_stake_nao_positiva(stake):
    from engine.agents import directional_contract as d
    from engine.agents.directional_contract import DirectionalContractError
    from test_directional_contract import record, scope

    with pytest.raises(DirectionalContractError, match='invalid_stake'):
        d.build_directional_vote(
            {'favor': record('CALL')}, trusted_scope=scope(),
            eligible_symbols=frozenset(('frxEURUSD',)),
            received_mono={'favor': 99}, now_mono=100,
            profile='forex_v1', trusted_stake=stake,
        )
