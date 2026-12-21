# v22x36s (o dono + decisão registrada item 3): na DEMO NAO existe
# pausa automatica por limite de perda diaria. O loss_latched segue
# REGISTRADO (observabilidade) mas NUNCA bloqueia a reserva. O
# kill_switch (set_kill manual/PARAR TUDO do dono) CONTINUA bloqueando
# - nao e pausa automatica, e o stop do dono.
import sqlite3
from decimal import Decimal

import pytest

from engine.execution.executor import install_intent_schema, _tx
from engine.risk.forex_control import (install_control, observe_net,
                                       read_control, set_kill)
from engine.risk.forex_streak import install_streak
from test_forex_intent_exposure import PAIRS
from test_forex_session_net_risk import risk
from engine.risk.forex_stake_cfg import ForexCfg
from engine.risk.manager import RiskManager, RiskLimits

DAY = 86_400_000


def _conn(tmp_path):
    c = sqlite3.connect(tmp_path / 'intent.sqlite',
                        isolation_level=None, timeout=.01)
    install_intent_schema(c)
    c.execute("PRAGMA busy_timeout=5000")
    install_control(c, "s", DAY + 1000)
    install_streak(c, "s")
    return c


def _reserve(c, *, daily_limit=False, **kwargs):
    args = dict(pair_scopes=PAIRS, session_start_ms=DAY + 1000,
                day_start_ms=DAY, symbol='frxEURUSD', decision_id=1,
                proposal_id='p', created_ms=DAY + 2000,
                control_session_id='s')
    args.update(kwargs)
    manager = risk()
    if daily_limit:
        manager = RiskManager(RiskLimits(), allow_fixture_no_intent_conn=True,
                              forex_cfg=ForexCfg(Decimal("1"), Decimal("10"), Decimal("10")))
    return manager.reserve_forex_intent(c, **args)


def test_loss_latched_registrado_mas_nao_bloqueia(tmp_path):
    c = _conn(tmp_path)
    try:
        # Perda diaria alem do limiar (-10): observe_net LATCHA.
        with _tx(c):
            st = observe_net(c, 's', DAY + 1500, -15,
                             limite_perda_diaria_usd=Decimal("10"))
        assert st['loss_latched'] is True
        with _tx(c):
            assert read_control(c, 's', DAY + 1600)['loss_latched'] is True
        # ...a reserva PASSA porque a perda REAL de hoje (intents liquidadas) e 0: o latch so
        # registra; quem bloqueia e a perda real contra o limite manual (ordem do dono 03:10).
        acc = {k: 'dot-t:forex:' + v for k, v in PAIRS.items()}
        assert _reserve(c, daily_limit=True, pair_scopes=acc) == acc['frxEURUSD'] + ':slot:87300:dec:1'
    finally:
        c.close()


def test_kill_switch_manual_continua_bloqueando(tmp_path):
    c = _conn(tmp_path)
    try:
        set_kill(c, 's', DAY + 1500, True)
        with pytest.raises(ValueError, match='forex_kill_switch'):
            _reserve(c)
        set_kill(c, 's', DAY + 1600, False)
        assert _reserve(c) == 'eur:slot:87300:dec:1'
    finally:
        c.close()
