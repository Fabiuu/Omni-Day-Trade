# v22x36q (o dono + decisão registrada): na DEMO NAO existe pausa
# automatica nenhuma por sequencia de perdas. Dois casos:
# (1) record_settlement NUNCA arma pause_until_ms (a streak segue
#     contando para estatistica);
# (2) uma pausa JA gravada antes do fix (estado do Driver: pause_until
#     22:30:01 BRT) NAO bloqueia a reserva - sem editar o banco, o
#     codigo novo simplesmente nao a aplica.
# So o STOP/PARAR TUDO do dono para a DEMO.
import sqlite3

from engine.execution.executor import install_intent_schema
from engine.risk.forex_control import install_control
from engine.risk.forex_streak import (DEFAULT_MAX_CONSECUTIVE,
                                      install_streak, read_streak,
                                      record_settlement)
from test_forex_intent_exposure import PAIRS
from test_forex_session_net_risk import risk

DAY = 86_400_000


def _conn(tmp_path):
    c = sqlite3.connect(tmp_path / 'intent.sqlite',
                        isolation_level=None, timeout=.01)
    install_intent_schema(c)
    c.execute("PRAGMA busy_timeout=5000")
    install_control(c, "s", DAY + 1000)
    install_streak(c, "s")
    return c


def _reserve(c, **kwargs):
    args = dict(pair_scopes=PAIRS, session_start_ms=DAY + 1000,
                day_start_ms=DAY, symbol='frxEURUSD', decision_id=1,
                proposal_id='p', created_ms=DAY + 2000,
                control_session_id='s')
    args.update(kwargs)
    return risk().reserve_forex_intent(c, **args)


def test_streak_conta_mas_pausa_nunca_e_armada(tmp_path):
    c = _conn(tmp_path)
    try:
        # 5 perdas consecutivas = o cruzamento que ARMARIA a pausa.
        for i in range(DEFAULT_MAX_CONSECUTIVE):
            r = record_settlement(
                c, session_id='s', event_id='e%d' % i,
                symbol='frxEURUSD', settled_ms=DAY + 1001 + i,
                profit=-1)
        assert r['streak'] == DEFAULT_MAX_CONSECUTIVE
        # Caso (1): a pausa NAO foi gravada; a streak segue contando.
        assert r['pause_until_ms'] == 0
        st = read_streak(c, 's', DAY + 1999)
        assert st['streak'] == DEFAULT_MAX_CONSECUTIVE
        assert st['paused'] is False
        # E a reserva passa (sem forex_paused): DEMO nunca pausa.
        assert _reserve(c) == 'eur:slot:87300:dec:1'
    finally:
        c.close()


def test_pausa_pre_gravada_nao_bloqueia_a_demo(tmp_path):
    c = _conn(tmp_path)
    try:
        # Estado atual: pause_until no futuro (22:30:01 BRT),
        # gravada ANTES do fix. Sem editar o banco: o codigo novo nao a
        # aplica. O UPDATE aqui so simula esse estado legado.
        futuro = DAY + 3_600_000
        c.execute('UPDATE forex_streak_state SET streak=?,'
                  ' pause_until_ms=? WHERE session_id=?',
                  (DEFAULT_MAX_CONSECUTIVE, futuro, 's'))
        # read_streak ainda REPORTA a pausa legada (observabilidade)...
        assert read_streak(c, 's', DAY + 1999)['paused'] is True
        # ...mas a reserva NAO a aplica: passa sem forex_paused.
        assert _reserve(c) == 'eur:slot:87300:dec:1'
    finally:
        c.close()
