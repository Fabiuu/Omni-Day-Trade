"""issue 70: achado_unico_na_janela so devolve
'achado' com EXATAMENTE 1 contrato aberto casando simbolo + tipo de
contrato + stake + janela da reserva (criterio do dono: NUNCA adotar
contrato aberto a mao ou de outro ciclo). 0 = 'nao_achado'; 2+, preco
ilegivel ou quase-candidato (mesmo simbolo e janela, tipo/stake
divergente) = 'ambiguidade'; forma errada = 'resposta_invalida'.
Nunca no-buy, nunca achado por suposicao."""
import json
from decimal import Decimal

import pytest

from engine.data.deriv_demo_reconciliation import achado_unico_na_janela
from test_forex_decision_evidence import NOW

OBS = NOW + 5000
SYM = 'frxGBPNZD'
CT = 'CALL'
PRICE = Decimal('1.00')


def _port(contracts, rid=11):
    return json.dumps(dict(req_id=rid, msg_type='portfolio',
                           echo_req=dict(portfolio=1, req_id=rid),
                           portfolio=dict(contracts=contracts)))


def _contrato(cid, symbol=SYM, purchase_ms=NOW, buy_price='1.00',
              contract_type=CT):
    return dict(contract_id=cid, symbol=symbol, contract_type=contract_type,
                purchase_time=purchase_ms // 1000, buy_price=buy_price)


def _acha(port, obs=OBS, known=(), reserved_ms=NOW, symbol=SYM):
    return achado_unico_na_janela(port, portfolio_request_id=11,
                                  reserved_ms=reserved_ms, observed_ms=obs,
                                  symbol=symbol, contract_type=CT,
                                  expected_price=PRICE,
                                  known_contract_ids=known)


def test_um_contrato_do_simbolo_na_janela_e_achado():
    r = _acha(_port([_contrato(22481783699)]))
    assert r['status'] == 'achado' and r['contract_id'] == 22481783699
    assert r['buy_price'] == Decimal('1.00') and r['retry_buy'] is False
    assert r['evidence']['portfolio_sha256']


def test_portfolio_vazio_e_nao_achado():
    r = _acha(_port([]))
    assert r['status'] == 'nao_achado' and r['no_buy_proven'] is False


def test_dois_candidatos_e_ambiguidade():
    r = _acha(_port([_contrato(111), _contrato(222)]))
    assert r['status'] == 'ambiguidade'


def test_outro_simbolo_nao_e_candidato():
    r = _acha(_port([_contrato(111, symbol='frxEURCAD')]))
    assert r['status'] == 'nao_achado'


def test_linha_sem_symbol_nunca_e_candidata():
    c = _contrato(111); del c['symbol']
    r = _acha(_port([c]))
    assert r['status'] == 'nao_achado'


def test_fora_da_janela_nao_e_candidato():
    r = _acha(_port([_contrato(111, purchase_ms=NOW - 60000)]))
    assert r['status'] == 'nao_achado'


def test_contract_id_conhecido_e_excluido():
    r = _acha(_port([_contrato(111)]), known=(111,))
    assert r['status'] == 'nao_achado'


def test_contract_id_bool_nao_e_candidato():
    r = _acha(_port([_contrato(True)]))
    assert r['status'] == 'nao_achado'


def test_preco_ilegivel_vira_ambiguidade_nunca_vazio_limpo():
    r = _acha(_port([_contrato(111, buy_price='abc')]))
    assert r['status'] == 'ambiguidade'


def test_resposta_invalida():
    r = _acha(json.dumps(dict(req_id=11, msg_type='portfolio',
                              echo_req=dict(portfolio=1, req_id=11),
                              portfolio=dict(contracts='oops'))))
    assert r['status'] == 'resposta_invalida'
    r2 = _acha('{"quebrado"')
    assert r2['status'] == 'resposta_invalida'


def test_simbolo_invalido_levanta():
    import pytest
    with pytest.raises(ValueError):
        _acha(_port([]), symbol='')


def test_tipo_de_contrato_divergente_e_ambiguidade_nunca_adota():
    # Mesmo simbolo e janela, mas PUT quando a proposta era CALL: contrato
    # aberto a mao ou de outro ciclo — NUNCA candidato (criterio do dono).
    r = _acha(_port([_contrato(111, contract_type='PUT')]))
    assert r['status'] == 'ambiguidade'


def test_stake_divergente_e_ambiguidade_nunca_adota():
    # Mesmo simbolo/tipo/janela, preco diferente do ask da proposta.
    r = _acha(_port([_contrato(111, buy_price='0.55')]))
    assert r['status'] == 'ambiguidade'


def test_tipo_ilegivel_em_linha_da_janela_e_ambiguidade():
    c = _contrato(111)
    del c['contract_type']
    r = _acha(_port([c]))
    assert r['status'] == 'ambiguidade'


def test_tipo_e_stake_exatos_seguem_achado():
    r = _acha(_port([_contrato(333, contract_type='PUT', buy_price='0.55')]),
              )
    r = achado_unico_na_janela(
        _port([_contrato(333, contract_type='PUT', buy_price='0.55')]),
        portfolio_request_id=11, reserved_ms=NOW, observed_ms=OBS,
        symbol=SYM, contract_type='PUT', expected_price=Decimal('0.55'))
    assert r['status'] == 'achado' and r['contract_id'] == 333
    assert r['buy_price'] == Decimal('0.55')


def test_criterios_tipo_e_stake_sao_obrigatorios():
    with pytest.raises(TypeError):
        achado_unico_na_janela(_port([]), portfolio_request_id=11,
                               reserved_ms=NOW, observed_ms=OBS, symbol=SYM,
                               known_contract_ids=())
