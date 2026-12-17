"""Guardas do item 14: mercado lateral manda o sinal fraco para a sombra.

Regra (desenho a partir do estado real do motor): o regime ja e
classificado por par (detect_regime) e registrado, mas nenhuma decisao
o usava para mandar sinal para a sombra. O sinal FRACO e o do tier
metade ([0.55,0.65)): em mercado lateral ele vira sombra (regra 20 -
registrado, nunca operado) em vez de operar com meio stake. Sinal
forte (>=0.65) em lateral opera normal; sem regime (None/'unknown')
nada muda (byte-identico); abaixo de 0.55 ja era sombra e segue com o
motivo antigo.
"""
import pytest

from engine.application.candidatos_borda import montar_candidatos
from engine.application.reserva_plano import reservas_do_plano
from engine.data.plano_borda import plano_borda
from engine.risk.stake_cadeia import stake_final


# --- stake_final: a regra ---

def test_lateral_meio_tier_vira_sombra():
    r = stake_final(confianca=0.60, calibrada=True, regime='sideways',
                regra20_ativa=True)
    assert r['sombra'] is True and r['stake'] == 0.0
    assert 'mercado_lateral_sombra' in r['motivos']


def test_lateral_bordas_do_tier_metade():
    for conf in (0.55, 0.64):
        r = stake_final(confianca=conf, calibrada=True, regime='sideways',
                    regra20_ativa=True)
        assert r['sombra'] is True and r['stake'] == 0.0
        assert 'mercado_lateral_sombra' in r['motivos']


def test_lateral_sinal_forte_opera_normal():
    r = stake_final(confianca=0.65, calibrada=True, regime='sideways')
    assert r['sombra'] is False and r['stake'] == 1.0
    r = stake_final(confianca=0.90, calibrada=True, regime='sideways')
    assert r['sombra'] is False and r['stake'] == 1.0


def test_lateral_abaixo_055_mantem_motivo_antigo():
    r = stake_final(confianca=0.54, calibrada=True, regime='sideways',
                regra20_ativa=True)
    assert r['sombra'] is True and r['stake'] == 0.0
    assert 'confianca_abaixo_0.55_sombra' in r['motivos']
    assert 'mercado_lateral_sombra' not in r['motivos']


def test_sem_lateral_meio_tier_opera_metade():
    for regime in (None, 'unknown', 'trend', 'volatile'):
        r = stake_final(confianca=0.60, calibrada=True, regime=regime)
        assert r['sombra'] is False and r['stake'] == 0.5
        assert 'tier_metade' in r['motivos']
        assert 'mercado_lateral_sombra' not in r['motivos']


def test_regime_invalido_fail_closed():
    for ruim in ('lateral', 'LATERAL', 'sideway', 123, True, 0.5, ['sideways']):
        with pytest.raises(ValueError):
            stake_final(confianca=0.60, calibrada=True, regime=ruim)


def test_lateral_forcada_mantem_motivo_forcada():
    r = stake_final(confianca=0.90, calibrada=True, forcada=True,
                    regime='sideways')
    assert r['sombra'] is True and r['stake'] == 0.0
    assert 'entrada_forcada_vira_sombra' in r['motivos']


def test_lateral_sombra_nao_consume_kelly_nem_streak():
    r = stake_final(confianca=0.60, calibrada=True, kelly_apto=True,
                    saldo=100000, mult_streak=0.5, regime='sideways',
                    regra20_ativa=True)
    assert r['sombra'] is True and r['stake'] == 0.0
    assert 'mercado_lateral_sombra' in r['motivos']


# --- plano_borda: a regra atravessa o plano ---

def test_plano_lateral_fraco_vira_sombra_e_forte_opera():
    fraco = {'symbol': 'frxEURUSD', 'direction': 'CALL', 'confianca': 0.60,
             'regime': 'sideways'}
    forte = {'symbol': 'frxGBPUSD', 'direction': 'PUT', 'confianca': 0.80,
             'regime': 'sideways'}
    p = plano_borda([fraco, forte], [], calibrada=True,
                    regra20_ativa=True)
    pf = [q for q in p['planos'] if q['symbol'] == 'frxEURUSD'][0]
    assert pf['sombra'] is True and pf['stake'] == 0.0
    assert 'mercado_lateral_sombra' in pf['motivos']
    pt = [q for q in p['planos'] if q['symbol'] == 'frxGBPUSD'][0]
    assert pt['sombra'] is False and pt['stake'] == 1.0


def test_plano_sem_regime_byte_identico():
    c = {'symbol': 'frxEURUSD', 'direction': 'CALL', 'confianca': 0.60}
    p = plano_borda([c], [], calibrada=True)
    assert p['planos'][0]['sombra'] is False
    assert p['planos'][0]['stake'] == 0.5
    assert 'tier_metade' in p['planos'][0]['motivos']


def test_plano_lateral_sombra_nao_consume_cascata_do_limite():
    fraco = {'symbol': 'frxEURUSD', 'direction': 'CALL', 'confianca': 0.60,
             'regime': 'sideways'}
    forte = {'symbol': 'frxGBPUSD', 'direction': 'PUT', 'confianca': 0.80,
             'regime': 'trend'}
    p = plano_borda([fraco, forte], [], calibrada=True,
                    limite_diario_usd=1.0, regra20_ativa=True)
    assert [q for q in p['planos'] if q['symbol'] == 'frxEURUSD'][0]['stake'] == 0.0
    # o forte recebe o limite cheio: a sombra nao reservou nada antes dele
    assert [q for q in p['planos'] if q['symbol'] == 'frxGBPUSD'][0]['stake'] == 1.0


# --- montar_candidatos: o regime atravessa ---

def test_candidatos_repassam_regime():
    r = montar_candidatos(
        [{'symbol': 'frxEURUSD', 'direction': 'CALL', 'confianca': 0.60,
          'regime': 'sideways'}], mapa=None)
    assert r['candidatos'][0]['regime'] == 'sideways'


def test_candidatos_sem_regime_nao_criam_chave():
    r = montar_candidatos(
        [{'symbol': 'frxEURUSD', 'direction': 'CALL', 'confianca': 0.60}],
        mapa=None)
    assert 'regime' not in r['candidatos'][0]


def test_candidatos_regime_invalido_recusa():
    with pytest.raises(ValueError, match='regime_invalido'):
        montar_candidatos(
            [{'symbol': 'frxEURUSD', 'direction': 'CALL', 'confianca': 0.60,
              'regime': 'lateral'}], mapa=None)


# --- ponta a ponta: a sombra NAO apaga o sinal ---

def test_sombra_lateral_registrada_e_nao_reservada():
    r = montar_candidatos(
        [{'symbol': 'frxEURUSD', 'direction': 'CALL', 'confianca': 0.60,
          'regime': 'sideways'},
         {'symbol': 'frxGBPUSD', 'direction': 'PUT', 'confianca': 0.80,
          'regime': 'sideways'}], mapa=None)
    p = plano_borda(r['candidatos'], [], calibrada=True,
                    regra20_ativa=True)
    prep = reservas_do_plano(p['planos'], cycle_id='borda3b:1')
    # o fraco vai para 'sombras' (registro), nunca para 'reservas'
    assert [s['symbol'] for s in prep['sombras']] == ['frxEURUSD']
    assert [s['symbol'] for s in prep['reservas']] == ['frxGBPUSD']
    sombra = prep['sombras'][0]
    assert sombra['direction'] == 'CALL'
    assert 'mercado_lateral_sombra' in sombra['motivos']
    assert sombra['confianca'] == 0.60
