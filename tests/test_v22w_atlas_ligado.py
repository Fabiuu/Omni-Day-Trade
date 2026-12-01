"""v22w (assistente item 5): Atlas LIGADO no caminho do aceite_1 —
ajuste real pos-direcao consolidada registrado; legado intacto sem
ajuste.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'scripts'))

import aceite_1_live_demo as aceite  # noqa: E402

USD_OK = {'available': True, 'label': 'PROXY', 'return': 0.001,
        'as_of_epoch': 1795400000, 'previous_epoch': 1795399940}

RECORDS_CALL = {
    'favor': dict(status='available', action='CALL', confidence=0.8),
    'contra': dict(status='available', action='CALL', confidence=0.6),
    'synthesis': dict(status='available', action='PUT', confidence=0.9),
    'timemachine': dict(status='unavailable', action=None,
                        confidence=None, reason_code='abstain'),
}

LEITURA = dict(agent='analyst_context_score', role='confidence_modifier',
               available=True, label='PROXY', usd_return=0.001,
               reason='context_available')


def test_ajuste_consolidado_retorna_dict_com_limites():
    ajuste = aceite._atlas_ajuste_consolidado(
        RECORDS_CALL, 'CALL', USD_OK, 'frxEURUSD',
        utc=lambda: 1795400000.0)
    assert type(ajuste) is dict
    # media dos vencedores CALL: (0.8 + 0.6) / 2 = 0.7; USD quote com
    # retorno positivo alinha PUT => CALL recebe -max_adjustment
    assert abs(ajuste['adjustment'] - (-0.05)) < 1e-9
    assert abs(ajuste['adjusted_confidence'] - 0.65) < 1e-9
    assert abs(ajuste['adjusted_confidence']
               - (0.7 + ajuste['adjustment'])) < 1e-9
    assert ajuste['calibrated'] is False


def test_ajuste_consolidado_sem_lado_ou_sem_usd_e_none():
    assert aceite._atlas_ajuste_consolidado(
        RECORDS_CALL, 'NO_TRADE_QUORUM', USD_OK, 'frxEURUSD') is None
    assert aceite._atlas_ajuste_consolidado(
        RECORDS_CALL, 'CALL', None, 'frxEURUSD') is None
    assert aceite._atlas_ajuste_consolidado(
        {}, 'CALL', USD_OK, 'frxEURUSD') is None
    # USD indisponivel/stale -> atlas devolve dict com adjustment 0
    # (reason usd_unavailable), NUNCA levanta
    usd_ruim = dict(USD_OK, available=False)
    ajuste = aceite._atlas_ajuste_consolidado(
        RECORDS_CALL, 'CALL', usd_ruim, 'frxEURUSD',
        utc=lambda: 1795400000.0)
    assert type(ajuste) is dict and ajuste['adjustment'] == 0.0
    assert ajuste['reason'] == 'usd_unavailable'


def test_atlas_aplicado_com_ajuste_registra_valor_real():
    ajuste = aceite._atlas_ajuste_consolidado(
        RECORDS_CALL, 'CALL', USD_OK, 'frxEURUSD',
        utc=lambda: 1795400000.0)
    reg = aceite._atlas_aplicado(
        {'analyst_context_score': LEITURA}, ajuste=ajuste)
    assert reg['adjustment'] == ajuste['adjustment']
    assert reg['adjusted_confidence'] == ajuste['adjusted_confidence']
    assert reg['reason'] != 'ajuste_nao_aplicado_neste_caminho'
    assert reg['leitura_reason'] == 'context_available'


def test_atlas_aplicado_sem_ajuste_legado_intacto():
    reg = aceite._atlas_aplicado({'analyst_context_score': LEITURA})
    assert reg['adjustment'] == 0.0
    assert reg['adjusted_confidence'] is None
    assert reg['reason'] == 'ajuste_nao_aplicado_neste_caminho'
    assert reg['leitura_reason'] == 'context_available'
