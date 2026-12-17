"""Regra 20 como chave liga/desliga, PADRAO DESLIGADA.

Filtro sombra de confianca fraca (conf<0.55 ou 0.55-0.65 lateral,
item 14) vira chave no painel de configuracoes
(regra20_sombra_confianca_fraca em config-local.json): padrao OFF de
fabrica/instalador/DEMO = confianca fraca COMPRA no tier metade;
ON = sombra so registra, comportamento antigo intacto. Entrada
forcada segue sombra sempre (fora do alcance da chave).
"""
import json

import pytest

from engine.api import config_local
from engine.application.dispatch_multi_ciclo import executar_borda
from engine.application.reserva_plano import reservas_do_plano
from engine.data.plano_borda import plano_borda
from engine.risk.stake_cadeia import e_sombra_lateral_fraca, stake_final
from engine.storage.ajustes_demo import CHAVES, le_toggles

FRACO = {'symbol': 'frxEURUSD', 'direction': 'CALL', 'confianca': 0.50}
LATERAL = {'symbol': 'frxGBPUSD', 'direction': 'PUT', 'confianca': 0.60,
           'regime': 'sideways'}


def test_padrao_desligada_conf_fraca_compra():
    r = stake_final(confianca=0.50, calibrada=True)
    assert r['sombra'] is False and r['stake'] == 0.5
    assert 'regra20_desligada_tier_metade' in r['motivos']


def test_padrao_desligada_lateral_fraco_compra():
    r = stake_final(confianca=0.60, calibrada=True, regime='sideways')
    assert r['sombra'] is False and r['stake'] == 0.5
    assert 'mercado_lateral_sombra' not in r['motivos']


def test_ligada_conf_fraca_vira_sombra():
    r = stake_final(confianca=0.50, calibrada=True, regra20_ativa=True)
    assert r['sombra'] is True and r['stake'] == 0.0
    assert 'confianca_abaixo_0.55_sombra' in r['motivos']


def test_ligada_lateral_fraco_vira_sombra():
    r = stake_final(confianca=0.60, calibrada=True, regime='sideways',
                    regra20_ativa=True)
    assert r['sombra'] is True and r['stake'] == 0.0
    assert 'mercado_lateral_sombra' in r['motivos']


def test_desligada_explicita_compra_e_forcada_segue_sombra():
    r = stake_final(confianca=0.40, calibrada=True, regra20_ativa=False)
    assert r['sombra'] is False and r['stake'] == 0.5
    r = stake_final(confianca=0.40, calibrada=True, forcada=True,
                    regra20_ativa=False)
    assert r['sombra'] is True and r['stake'] == 0.0


def test_regra20_tipo_invalido_fail_closed():
    for ruim in ('sim', 1, None, ['on']):
        with pytest.raises(ValueError):
            stake_final(confianca=0.50, calibrada=True,
                        regra20_ativa=ruim)


def test_predicado_lateral_respeita_chave():
    assert e_sombra_lateral_fraca(0.60, 'sideways') is False
    assert e_sombra_lateral_fraca(
        0.60, 'sideways', regra20_ativa=True) is True


def test_plano_padrao_reserva_fraco_e_ligada_registra_sombra():
    p = plano_borda([FRACO, LATERAL], [], calibrada=True)
    prep = reservas_do_plano(p['planos'], cycle_id='borda3b:1')
    assert {r['symbol'] for r in prep['reservas']} == {
        'frxEURUSD', 'frxGBPUSD'}
    assert prep['sombras'] == []
    p = plano_borda([FRACO, LATERAL], [], calibrada=True,
                    regra20_ativa=True)
    prep = reservas_do_plano(p['planos'], cycle_id='borda3b:1')
    assert prep['reservas'] == []
    assert {s['symbol'] for s in prep['sombras']} == {
        'frxEURUSD', 'frxGBPUSD'}


def test_dispatch_padrao_compra_fraco():
    aplicadas = []
    out = executar_borda([FRACO], [], cycle_id='c1', calibrada=True,
                         gate=lambda: None,
                         aplicar=lambda r: aplicadas.append(r['symbol']))
    assert aplicadas == ['frxEURUSD'] and out['sombras'] == []


def test_chave_padrao_off_nas_prefs_e_nos_toggles(tmp_path):
    assert config_local._CHAVES_PREFS[
        'regra20_sombra_confianca_fraca'] is bool
    assert config_local._PREFS_PADRAO[
        'regra20_sombra_confianca_fraca'] is False
    assert 'regra20_sombra_confianca_fraca' in CHAVES
    assert le_toggles(tmp_path)['regra20_sombra_confianca_fraca'] is False
    (tmp_path / 'config-local.json').write_text(json.dumps(
        {'regra20_sombra_confianca_fraca': True}), encoding='utf-8')
    assert le_toggles(tmp_path)['regra20_sombra_confianca_fraca'] is True
    (tmp_path / 'config-local.json').write_text(json.dumps(
        {'regra20_sombra_confianca_fraca': 'sim'}), encoding='utf-8')
    assert le_toggles(tmp_path)['regra20_sombra_confianca_fraca'] is False
