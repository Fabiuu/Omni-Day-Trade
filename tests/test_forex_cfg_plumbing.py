import sqlite3
from decimal import Decimal

import pytest

from engine.execution.executor import _tx, install_intent_schema
from engine.risk.forex_control import install_control
from engine.risk.manager import RiskLimits, RiskManager
from engine.risk.forex_settlement import observe_forex_settlement_in_tx
from engine.risk.forex_stake_cfg import ForexCfg
from engine.risk.forex_streak import install_streak
from test_forex_intent_exposure import PAIRS, seed
from test_forex_settlement import bought, update

DAY = 86_400_000
DIGEST = 'a' * 64


@pytest.fixture
def conn(tmp_path):
    c = sqlite3.connect(tmp_path / 'cfg-plumbing.sqlite', isolation_level=None)
    install_intent_schema(c)
    install_control(c, 's', DAY + 1000)
    install_streak(c, 's')
    yield c
    c.close()


def _settle_loss(c, manager):
    bought(c, 'prior', cid=99)
    with _tx(c):
        update(c, 'prior', -9, DAY // 1000 + 2)
    bought(c, 'loss', cid=1)
    with _tx(c):
        update(c, 'loss', -1, DAY // 1000 + 3)
        result = observe_forex_settlement_in_tx(
            c, manager, control_session_id='s', pair_scopes=PAIRS,
            session_start_ms=DAY + 1000, day_start_ms=DAY,
            symbol='frxEURUSD', idempotency_key='loss', contract_id=1,
            digest=DIGEST, observed_ms=(DAY // 1000 + 3) * 1000,
        )
    return result


def _risk(**kwargs):
    return RiskManager(RiskLimits(), allow_fixture_no_intent_conn=True, **kwargs)


def test_settlement_latch_com_limite_da_cfg(conn):
    manager = _risk(forex_cfg=ForexCfg(Decimal('1'), None, Decimal('10')))
    out = _settle_loss(conn, manager)
    assert out['net_pnl_usd'] == '-10'
    assert out['control']['loss_latched'] is True


@pytest.mark.parametrize('configured', [True, False])
def test_settlement_sem_limite_nunca_latcha(conn, configured):
    manager = (_risk(forex_cfg=ForexCfg(Decimal('1'), None, None))
               if configured else _risk())
    out = _settle_loss(conn, manager)
    assert out['net_pnl_usd'] == '-10'
    assert out['control']['loss_latched'] is False


def test_stake_235_aceita_proposta_235_na_reserva(conn):
    seed(conn, 'existing', state='intent', created=DAY + 1500,
         ask=2.35)
    manager = _risk(forex_cfg=ForexCfg(Decimal('2.35'), None, None))
    assert manager.reserve_forex_intent(
        conn, pair_scopes=PAIRS, session_start_ms=DAY + 1000,
        day_start_ms=DAY, symbol='frxGBPUSD', decision_id=1,
        proposal_id='p', created_ms=DAY + 2000, control_session_id='s',
    ) == 'gbp:slot:87300:dec:1'


def test_stake_235_sem_cfg_rejeita_stake_fixa(conn):
    seed(conn, 'existing', state='intent', created=DAY + 1500,
         ask=2.35)
    manager = _risk()
    with pytest.raises(ValueError, match='invalid_fixed_stake'):
        manager.reserve_forex_intent(
            conn, pair_scopes=PAIRS, session_start_ms=DAY + 1000,
            day_start_ms=DAY, symbol='frxEURUSD', decision_id=1,
            proposal_id='p', created_ms=DAY + 2000, control_session_id='s',
        )
