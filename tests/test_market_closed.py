# v22x36: teste provando que a recusa de mercado fechado (borda 18:00) vira
# market_closed limpo (sem intent unknown, sem HALT) e o _diag_exc loga
# codigo/classe estruturados (assistente + Driver).
import sys
sys.path.insert(0, '.')
from scripts.aceite_1_live_demo import _is_market_closed, _diag_exc
from engine.data.deriv_demo_readonly import DemoReadOnlyError


def test_contract_buy_validation_duration_e_market_closed():
    # A recusa provada (Driver 18:35): ContractBuyValidationError campo duration.
    exc = DemoReadOnlyError(codigo='ContractBuyValidationError',
                            classe='ErroApi', campo='duration')
    assert _is_market_closed(exc)
    d = _diag_exc(exc)
    assert d['gate_erro'] == 'DemoReadOnlyError'
    assert d['gate_erro_codigo'] == 'ContractBuyValidationError'
    assert d['gate_erro_classe'] == 'ErroApi'


def test_codigo_mercado_fechado_e_market_closed():
    assert _is_market_closed(DemoReadOnlyError(codigo='MarketIsClosed', classe='ErroApi'))
    assert _is_market_closed(DemoReadOnlyError(codigo='MarketClosed', classe='ErroApi'))


def test_outro_erro_nao_e_market_closed():
    assert not _is_market_closed(DemoReadOnlyError(codigo='OtherError', classe='ErroApi'))
    # ContractBuyValidationError em outro campo (price) NAO e mercado fechado.
    assert not _is_market_closed(DemoReadOnlyError(
        codigo='ContractBuyValidationError', classe='ErroApi', campo='price'))


def test_diag_exc_sem_codigo_estruturado_usa_str():
    # Sem codigo estruturado, o _diag_exc cai no str(exc) (engine.*).
    exc = DemoReadOnlyError(classe='ErroApi')
    d = _diag_exc(exc)
    assert d['gate_erro'] == 'DemoReadOnlyError'
