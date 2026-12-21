import pytest
from calendar import timegm

from test_forex_persistent_session import db, PAIRS, DAY
from engine.risk.manager import RiskManager, RiskLimits
from engine.risk.forex_stake_cfg import cfg_do_env
from engine.risk.forex_persistent_session import load_or_create_risk_context
from engine.risk.forex_perda_dia import net_dia_conta, inicio_dia_brt_s, ref_da_conta


def risk(env):
    return RiskManager(RiskLimits(), allow_fixture_no_intent_conn=True,
                       forex_cfg=cfg_do_env(env))


def _setup(tmp_path, env, *, loss=-10, created_ms=DAY + 2000,
           settle_epoch=DAY // 1000 + 3):
    c = db(tmp_path / 'risk.sqlite')
    ctx = load_or_create_risk_context(c, pair_scopes=PAIRS, now_ms=DAY + 1000)
    c.execute("INSERT INTO order_intents(idempotency_key,scope,decision_id,proposal_id,ask_price,created_ms,state,settle_profit,settle_epoch,settle_digest,settle_status) VALUES(?,?,1,'fixture',1,?,'settled',?,?,'digest','lost')",
              ('loss', PAIRS['frxGBPUSD'], created_ms, str(loss), settle_epoch))
    return c, ctx, risk(env)


def _reserve(c, ctx, manager):
    return manager.reserve_forex_intent(
        c, pair_scopes=dict(ctx.pair_scopes),
        session_start_ms=DAY + 1000, day_start_ms=DAY,
        symbol='frxGBPUSD', decision_id=2, proposal_id='fixture2',
        created_ms=DAY + 6000, control_session_id=ctx.control_session_id)


def _key():
    return PAIRS['frxGBPUSD'] + ':slot:87300:dec:2'


def test_sessao_configurada_bloqueia(tmp_path):
    c, ctx, manager = _setup(tmp_path, {'ODT_FOREX_LIMITE_PERDA_SESSAO_USD': '10'})
    with pytest.raises(ValueError, match='forex_session_net_loss_limit'):
        _reserve(c, ctx, manager)


def test_diario_configurado_bloqueia_por_perda_de_sessao_anterior(tmp_path):
    c, ctx, manager = _setup(
        tmp_path, {'ODT_FOREX_LIMITE_PERDA_DIARIA_USD': '10'},
        created_ms=DAY + 10, settle_epoch=DAY // 1000 + 1)
    with pytest.raises(ValueError, match='forex_daily_net_loss_limit'):
        _reserve(c, ctx, manager)


def test_sessao_estoura_primeiro(tmp_path):
    c, ctx, manager = _setup(tmp_path, {
        'ODT_FOREX_LIMITE_PERDA_SESSAO_USD': '10',
        'ODT_FOREX_LIMITE_PERDA_DIARIA_USD': '1000'})
    with pytest.raises(ValueError, match='forex_session_net_loss_limit'):
        _reserve(c, ctx, manager)


def test_diario_estoura_primeiro(tmp_path):
    c, ctx, manager = _setup(tmp_path, {
        'ODT_FOREX_LIMITE_PERDA_SESSAO_USD': '50',
        'ODT_FOREX_LIMITE_PERDA_DIARIA_USD': '10'},
        created_ms=DAY + 10, settle_epoch=DAY // 1000 + 1)
    with pytest.raises(ValueError, match='forex_daily_net_loss_limit'):
        _reserve(c, ctx, manager)


def test_limite_vazio_nunca_bloqueia(tmp_path):
    c, ctx, manager = _setup(tmp_path, {}, loss=-500)
    assert _reserve(c, ctx, manager) == _key()


def test_sem_estourar_reserva_passa(tmp_path):
    c, ctx, manager = _setup(tmp_path, {
        'ODT_FOREX_LIMITE_PERDA_SESSAO_USD': '10',
        'ODT_FOREX_LIMITE_PERDA_DIARIA_USD': '10'}, loss=-5)
    assert _reserve(c, ctx, manager) == _key()


def test_perda_dia_funcoes(tmp_path, capsys):
    c = db(tmp_path / 'risk.sqlite')
    ref = 'dot-' + 'a' * 32
    def insert(key, scope, value, epoch):
        c.execute("INSERT INTO order_intents(idempotency_key,scope,decision_id,proposal_id,ask_price,created_ms,state,settle_profit,settle_epoch,settle_digest,settle_status) VALUES(?,?,1,'fixture',1,?,'settled',?,?,'digest','lost')",
                  (key, scope, DAY + 2000, value, epoch))
    insert('loss', PAIRS['frxGBPUSD'], '-10', DAY // 1000 + 3)
    assert net_dia_conta(c, ref, DAY // 1000) == Decimal('-10')
    assert ref_da_conta(PAIRS) == ref
    insert('p1', PAIRS['frxEURUSD'], '-2.35', DAY // 1000 + 4)
    insert('p2', PAIRS['frxUSDJPY'], '-2.35', DAY // 1000 + 4)
    insert('p3', PAIRS['frxGBPUSD'], '-2.35', DAY // 1000 + 4)
    got = net_dia_conta(c, ref, DAY // 1000)
    assert isinstance(got, Decimal)
    assert got == Decimal('-17.05')
    c_exact = db(tmp_path / 'exact.sqlite')
    for i, symbol in enumerate(('frxEURUSD', 'frxGBPUSD', 'frxUSDJPY')):
        c_exact.execute("INSERT INTO order_intents(idempotency_key,scope,decision_id,proposal_id,ask_price,created_ms,state,settle_profit,settle_epoch,settle_digest,settle_status) VALUES(?,?,1,'fixture',1,?,'settled','-2.35',?,'digest','lost')",
                        (f'exact{i}', PAIRS[symbol], DAY + 2000,
                         DAY // 1000 + 4))
    exact = net_dia_conta(c_exact, ref, DAY // 1000)
    assert isinstance(exact, Decimal)
    assert exact == Decimal('-7.05')
    c.execute("UPDATE order_intents SET settle_profit='3' WHERE idempotency_key='p3'")
    assert net_dia_conta(c, ref, DAY // 1000) == Decimal('-11.7')
    insert('yesterday', PAIRS['frxEURUSD'], '-99', DAY // 1000 - 86401)
    insert('other', 'dot-' + 'b' * 32 + ':forex:frxEURUSD', '-99', DAY // 1000 + 9)
    assert net_dia_conta(c, ref, DAY // 1000) == Decimal('-11.7')
    c.execute("UPDATE order_intents SET settle_profit='NaN' WHERE idempotency_key='p1'")
    with pytest.raises(ValueError, match='invalid_settle_profit'):
        net_dia_conta(c, ref, DAY // 1000)
    mixed = dict(PAIRS)
    mixed['frxGBPUSD'] = 'dot-' + 'b' * 32 + ':forex:frxGBPUSD'
    with pytest.raises(ValueError, match='invalid_pair_scopes_ref'):
        ref_da_conta(mixed)
    err = capsys.readouterr().err
    assert 'invalid_pair_scopes_ref' in err
    assert 'dot-' not in err


def test_inicio_dia_brt():
    t0 = timegm((2026, 12, 5, 3, 0, 0))
    assert inicio_dia_brt_s(t0 - 1) == t0 - 86400
    assert inicio_dia_brt_s(t0 + 1) == t0
    u0 = timegm((2026, 12, 5, 0, 0, 0))
    assert inicio_dia_brt_s(u0 - 1) == t0 - 86400
    assert inicio_dia_brt_s(u0 + 1) == t0 - 86400


def _insert_settled(c, scope, key, profit, epoch, created_ms):
    c.execute("INSERT INTO order_intents(idempotency_key,scope,decision_id,proposal_id,ask_price,created_ms,state,settle_profit,settle_epoch,settle_digest,settle_status) VALUES(?,?,1,'fixture',1,?,'settled',?,?,'digest','lost')",
              (key, scope, created_ms, str(profit), epoch))


def _reserve_at(c, ctx, manager, created_ms):
    return manager.reserve_forex_intent(
        c, pair_scopes=dict(ctx.pair_scopes),
        session_start_ms=ctx.session_start_ms,
        day_start_ms=created_ms // 86_400_000 * 86_400_000,
        symbol='frxGBPUSD', decision_id=2, proposal_id='fixture2',
        created_ms=created_ms, control_session_id=ctx.control_session_id)


def test_reserva_virada_brt_reinicia(tmp_path):
    t0 = timegm((2026, 12, 5, 3, 0, 0))
    env = {'ODT_FOREX_LIMITE_PERDA_DIARIA_USD': '10'}
    c = db(tmp_path / 'risk.sqlite')
    ctx = load_or_create_risk_context(c, pair_scopes=PAIRS,
                                      now_ms=(t0 + 1) * 1000 - 1000)
    manager = risk(env)
    _insert_settled(c, PAIRS['frxGBPUSD'], 'prior', '-10', t0 - 2,
                    t0 * 1000 - 5000)
    assert _reserve_at(c, ctx, manager, (t0 + 1) * 1000) == PAIRS['frxGBPUSD'] + ':slot:' + str(-((-(t0 + 1)) // 900) * 900) + ':dec:2'
    c.close()

    c = db(tmp_path / 'risk2.sqlite')
    ctx = load_or_create_risk_context(c, pair_scopes=PAIRS,
                                      now_ms=(t0 + 1) * 1000 - 1000)
    _insert_settled(c, PAIRS['frxGBPUSD'], 'prior', '-10', t0,
                    t0 * 1000 - 5000)
    with pytest.raises(ValueError, match='forex_daily_net_loss_limit'):
        _reserve_at(c, ctx, manager, (t0 + 1) * 1000)
    c.close()


def test_reserva_virada_utc_nao_reinicia(tmp_path):
    u0 = timegm((2026, 12, 5, 0, 0, 0))
    c = db(tmp_path / 'risk.sqlite')
    ctx = load_or_create_risk_context(c, pair_scopes=PAIRS,
                                      now_ms=(u0 + 1) * 1000 - 1000)
    _insert_settled(c, PAIRS['frxGBPUSD'], 'prior', '-10', u0 - 1,
                    u0 * 1000 - 5000)
    with pytest.raises(ValueError, match='forex_daily_net_loss_limit'):
        _reserve_at(c, ctx, risk({'ODT_FOREX_LIMITE_PERDA_DIARIA_USD': '10'}),
                    (u0 + 1) * 1000)
    c.close()


def test_formato_real_de_pair_scopes(tmp_path):
    ref = 'dot-' + 'c' * 32
    scopes = {symbol: ref + ':forex:' + symbol
              for symbol in ('frxEURUSD', 'frxGBPUSD', 'frxUSDJPY')}
    c = db(tmp_path / 'risk.sqlite')
    ctx = load_or_create_risk_context(c, pair_scopes=scopes, now_ms=DAY + 1000)
    _insert_settled(c, scopes['frxEURUSD'], 'prior', '-10', DAY // 1000 + 3,
                    DAY + 2000)
    with pytest.raises(ValueError, match='forex_daily_net_loss_limit'):
        _reserve(c, ctx, risk({'ODT_FOREX_LIMITE_PERDA_DIARIA_USD': '10'}))
    c.close()

    c = db(tmp_path / 'risk2.sqlite')
    ctx = load_or_create_risk_context(c, pair_scopes=scopes, now_ms=DAY + 1000)
    assert _reserve(c, ctx, risk({'ODT_FOREX_LIMITE_PERDA_DIARIA_USD': '10'})) == scopes['frxGBPUSD'] + ':slot:87300:dec:2'
    c.close()


# --- caminho do UNKNOWN (persist_demo_unknown) aplica os mesmos limites ---
from decimal import Decimal  # noqa: E402
from engine.application.forex_demo_dispatch_ledger import (  # noqa: E402
    snapshot_reserved_demo_intent, persist_demo_unknown)
from test_forex_ledger_stake_pin import reserved  # noqa: E402
from test_forex_decision_evidence import NOW  # noqa: E402


def _unknown_risk(env):
    return RiskManager(RiskLimits(), allow_fixture_no_intent_conn=True,
                       forex_cfg=cfg_do_env(dict(env, ODT_FOREX_STAKE_USD='2.35')))


async def _unknown_com_perda(tmp_path, env, created_ms, perda='-10'):
    con, ctx, row, proposal, ref = await reserved(tmp_path)
    if perda is not None:
        con.execute("INSERT INTO order_intents(idempotency_key,scope,decision_id,proposal_id,ask_price,created_ms,state,settle_profit,settle_epoch,settle_digest,settle_status) VALUES('prior',?,99,'p0',2.35,?,'settled',?,?,'digest','lost')",
                    (ref + ':forex:frxGBPUSD', created_ms(ctx), perda, NOW // 1000))
    binding = snapshot_reserved_demo_intent(con, context=ctx, symbol=row[2], decision_row=row,
        proposal_id=proposal, now_ms=NOW, stake_usd=Decimal('2.35'))
    try:
        return persist_demo_unknown(con, binding=binding, context=ctx, risk=_unknown_risk(env), now_ms=NOW)
    finally:
        con.close()


@pytest.mark.asyncio
async def test_unknown_diario_configurado_bloqueia(tmp_path):
    with pytest.raises(ValueError, match='forex_daily_net_loss_limit'):
        await _unknown_com_perda(tmp_path, {'ODT_FOREX_LIMITE_PERDA_DIARIA_USD': '10'},
                                 lambda ctx: ctx.session_start_ms - 1)


@pytest.mark.asyncio
async def test_unknown_sessao_configurada_bloqueia(tmp_path):
    with pytest.raises(ValueError, match='forex_session_net_loss_limit'):
        await _unknown_com_perda(tmp_path, {'ODT_FOREX_LIMITE_PERDA_SESSAO_USD': '10'},
                                 lambda ctx: ctx.session_start_ms + 1)


@pytest.mark.asyncio
async def test_unknown_limite_vazio_nunca_bloqueia(tmp_path):
    assert await _unknown_com_perda(tmp_path, {}, lambda ctx: ctx.session_start_ms + 1, perda='-500') is True
