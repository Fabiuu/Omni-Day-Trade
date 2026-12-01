"""Estresse offline da prova de nao-compra: respostas fora do formato,
tipos errados, campos extras, 500 linhas, listas gigantes. Regra: ou
no_buy_proven com ZERO candidato, ou manual_review. Nunca resolve por
engano e nunca levanta."""
import json

import pytest

from engine.data.deriv_demo_reconciliation import prova_sem_compra
from test_forex_decision_evidence import NOW

OBS = NOW + 1000000


def _port(contracts, rid=11, extra=None):
    d = dict(req_id=rid, msg_type='portfolio',
             echo_req=dict(portfolio=1, req_id=rid),
             portfolio=dict(contracts=contracts))
    d.update(extra or {})
    return json.dumps(d)


def _pt(rows, rid=12, count=None):
    return json.dumps(dict(
        req_id=rid, msg_type='profit_table',
        echo_req=dict(profit_table=1, date_from=NOW // 1000 - 60, limit=500,
                      offset=0, sort='DESC', req_id=rid),
        profit_table=dict(transactions=rows,
                          count=len(rows) if count is None else count)))


def _p(port, pt, **kw):
    base = dict(portfolio_request_id=11, profit_request_id=12,
                reserved_ms=NOW, observed_ms=OBS)
    base.update(kw)
    return prova_sem_compra(port, pt, **base)


def test_campos_extras_irrelevantes_nao_atrapalham_a_prova_valida():
    antigo = dict(contract_id=1, purchase_time=NOW // 1000 - 9999,
                  extra='x', buy_price=1.0, longcode='y' * 300)
    r = _p(_port([antigo], extra={'zzz': 1}), _pt([antigo]))
    assert r['status'] == 'no_buy_proven'


@pytest.mark.parametrize('contrato', [
    {'contract_id': 9, 'purchase_time': 'agora'},       # tipo errado
    {'contract_id': 9, 'purchase_time': None},
    {'contract_id': 9, 'purchase_time': True},          # bool nao e int
    {'contract_id': 9, 'purchase_time': 1.5},
    {'contract_id': 9, 'date_start': '2027'},
    {'contract_id': 'x'},
    {},
    {'purchase_time': NOW // 1000},                     # sem id, na janela
    {'contract_id': 9, 'purchase_time': NOW // 1000 - 10},   # borda -10 s
    {'contract_id': 9, 'purchase_time': NOW // 1000 + 30},   # borda +30 s
])
def test_portfolio_com_contrato_estranho_nunca_prova(contrato):
    r = _p(_port([contrato]), _pt([]))
    assert r['status'] == 'manual_review' and r['no_buy_proven'] is False


@pytest.mark.parametrize('linha', [
    {'contract_id': 9},
    {'contract_id': 9, 'purchase_time': '1'},
    {'contract_id': 9, 'purchase_time': True},
    {'contract_id': 9, 'purchase_time': NOW // 1000 + 1},
])
def test_profit_table_com_linha_estranha_nunca_prova(linha):
    r = _p(_port([]), _pt([linha]))
    assert r['status'] == 'manual_review'


def test_paginacao_e_limites():
    assert _p(_port([]), _pt([], count=501))['status'] == 'manual_review'
    cheias = [dict(contract_id=i, purchase_time=1) for i in range(500)]
    # 500 linhas antigas e count 500: prova valida (todas fora da janela)
    assert _p(_port([]), _pt(cheias))['status'] == 'no_buy_proven'
    # count menor que as linhas: inconsistente
    assert _p(_port([]), _pt(cheias[:3], count=1))['status'] == 'manual_review'
    # 501 linhas (acima do limite do pedido)
    assert _p(_port([]), _pt(cheias + [cheias[0]], count=501))[
        'status'] == 'manual_review'


@pytest.mark.parametrize('port,pt', [
    (None, None), (b'', b''), ('[]', '[]'), ('{}', '{}'), ('null', 'null'),
    ('{"portfolio": 1}', '{"profit_table": 1}'),
    ('x' * 300000, 'y' * 300000),                       # grande demais
    ('{"msg_type":"portfolio","req_id":11,"portfolio":{"contracts":{}}}',
     '{}'),
    ('NaN', 'NaN'),
])
def test_lixo_nunca_levanta_e_nunca_prova(port, pt):
    try:
        r = _p(port, pt)
    except ValueError:
        return  # entradas nao-texto sao recusadas na validacao
    assert r['status'] == 'manual_review'


def test_ids_de_request_e_relogio_invalidos_sao_recusados():
    for kw in (dict(portfolio_request_id='1'), dict(reserved_ms=-1),
               dict(observed_ms=True)):
        with pytest.raises(ValueError):
            _p(_port([]), _pt([]), **kw)


def test_contrato_conhecido_so_exclui_pelo_id_exato():
    sem_hora = {'contract_id': 2}
    assert _p(_port([sem_hora]), _pt([]), known_contract_ids=(2,))[
        'status'] == 'no_buy_proven'
    assert _p(_port([sem_hora]), _pt([]), known_contract_ids=('2', True))[
        'status'] == 'manual_review'
