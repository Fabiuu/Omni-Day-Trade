import ast,inspect
from decimal import Decimal, localcontext
import pytest
from engine.risk import manager
from engine.risk.manager import RiskManager,RiskLimits,DayState


def risk():return RiskManager(RiskLimits(),allow_fixture_no_intent_conn=True)


@pytest.mark.parametrize('net,reserved,allowed',[(0,0,True),(-2,0,True),(-9,0,True),(-9,1,False),(-10,0,False),(-11,0,False),(2,3,True),(-8.999999999,0,True),(-9.000000001,0,False)])
def test_net_and_reserved_boundaries(net,reserved,allowed):
    ok,reasons=risk().check_forex_session(net_pnl_usd=net,reserved_count=reserved,limite_perda_sessao_usd=Decimal("10"))
    assert ok is allowed and bool(reasons) is not allowed
    if net<=-10:assert 'forex_session_net_loss_limit' in reasons
    if net==-9 and reserved==1:assert reasons==['forex_session_reserved_exposure']


@pytest.mark.parametrize('changes',[{'net_pnl_usd':True},{'net_pnl_usd':float('nan')},{'net_pnl_usd':float('inf')},{'net_pnl_usd':10**1000},{'reserved_count':True},{'reserved_count':-1},{'reserved_count':.5},{'stake_usd':True},{'stake_usd':0},{'stake_usd':'2'}])
def test_invalid_values(changes):
    args=dict(net_pnl_usd=0,reserved_count=0);args.update(changes)
    with pytest.raises(ValueError):risk().check_forex_session(**args)


def test_existing_class_and_percent_legacy_unchanged():
    tree=ast.parse(inspect.getsource(manager))
    assert len([n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='RiskManager'])==1
    r=risk();assert callable(r.check) and callable(r.size_stake)
    from types import SimpleNamespace
    ok,reasons=r.check(SimpleNamespace(stake=1),DayState(bankroll=100,daily_loss=5))
    assert not ok and 'perda máxima do dia atingida' in reasons
    assert r.check_forex_session(net_pnl_usd=-2,reserved_count=0)==(True,[])
    with localcontext() as ctx:
        ctx.prec=2
        assert r.check_forex_session(net_pnl_usd=-9.000000001,reserved_count=0,limite_perda_sessao_usd=Decimal("10"))[0] is False
        assert ctx.prec==2


def test_limite_diario_aceito_e_barra():
    assert risk().check_forex_session(net_pnl_usd=Decimal("-10"),reserved_count=0,limite_perda_diaria_usd=Decimal("10"))==(False,["forex_daily_net_loss_limit","forex_daily_reserved_exposure"])
    assert risk().check_forex_session(net_pnl_usd=Decimal("-8.5"),reserved_count=1,limite_perda_diaria_usd=Decimal("10"))==(False,["forex_daily_reserved_exposure"])
    assert risk().check_forex_session(net_pnl_usd=Decimal("-8.5"),reserved_count=0,limite_perda_diaria_usd=Decimal("10"))==(True,[])


@pytest.mark.parametrize('v',(0,-1,"10",True,Decimal("NaN"),float("nan")))
def test_limite_diario_invalido(v):
    with pytest.raises(ValueError,match="invalid_limite_perda_diaria_usd"):
        risk().check_forex_session(net_pnl_usd=0,reserved_count=0,limite_perda_diaria_usd=v)


def test_ambos_limites_sao_recusados():
    with pytest.raises(ValueError,match="limites_sessao_e_diario_exclusivos"):
        risk().check_forex_session(net_pnl_usd=Decimal("-5"),reserved_count=0,limite_perda_sessao_usd=Decimal("10"),limite_perda_diaria_usd=Decimal("5"))


def test_gate_exposicao_usa_a_stake():
    from engine.risk.forex_stake_cfg import cfg_do_env
    cfg=cfg_do_env({"ODT_FOREX_STAKE_USD":"2.35","ODT_FOREX_LIMITE_PERDA_DIARIA_USD":"10"})
    r=RiskManager(RiskLimits(),allow_fixture_no_intent_conn=True,forex_cfg=cfg)
    args=dict(net_pnl_usd=Decimal("-6"),reserved_count=1,limite_perda_diaria_usd=Decimal("10"))
    assert r.check_forex_session(**args,stake_usd=Decimal("2.35"))==(False,["forex_daily_reserved_exposure"])
    assert r.check_forex_session(**args,stake_usd=Decimal("1"))==(True,[])
