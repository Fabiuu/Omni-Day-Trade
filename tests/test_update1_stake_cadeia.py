"""Guardas da cadeia do stake final (3B rev4: itens 2, 9, 10, 15, Kelly)."""
import pytest

from engine.risk.stake_cadeia import stake_final


def test_base_fixa_usd1_sem_kelly():
    r = stake_final(confianca=0.7, calibrada=True, saldo=10000)
    assert r['stake'] == 1.0 and r['base'] == 1.0
    assert 'base_fixa_usd1' in r['motivos']


def test_kelly_so_com_apto_e_clamp_1_a_5():
    r = stake_final(confianca=0.7, calibrada=True, kelly_apto=True,
                    saldo=100000)
    assert r['base'] == 5.0 and r['stake'] == 5.0
    r = stake_final(confianca=0.7, calibrada=True, kelly_apto=True, saldo=50)
    assert r['base'] == 1.0
    r = stake_final(confianca=0.7, calibrada=True, kelly_apto=False,
                    saldo=100000)
    assert r['base'] == 1.0  # nunca assume Kelly


def test_tiers_aprovados():
    assert stake_final(confianca=0.65, calibrada=True)['stake'] == 1.0
    r = stake_final(confianca=0.60, calibrada=True)
    assert r['stake'] == 0.5 and 'tier_metade' in r['motivos']
    assert stake_final(confianca=0.55, calibrada=True)['stake'] == 0.5


def test_abaixo_de_055_sombra():
    # Regra 20 LIGADA: abaixo de 0.55 vira sombra (desligada compra,
    # coberto em test_regra20_chave.py).
    r = stake_final(confianca=0.54, calibrada=True, regra20_ativa=True)
    assert r['sombra'] is True and r['stake'] == 0.0
    assert 'confianca_abaixo_0.55_sombra' in r['motivos']


def test_entrada_forcada_sempre_sombra():
    r = stake_final(confianca=0.9, calibrada=True, forcada=True)
    assert r['sombra'] is True and r['stake'] == 0.0
    assert 'entrada_forcada_vira_sombra' in r['motivos']


def test_confianca_bruta_rotulada():
    r = stake_final(confianca=0.7, calibrada=False)
    assert r['confianca_rotulo'] == 'bruta_nao_calibrada'
    assert 'confianca_bruta_rotulada' in r['motivos']
    r = stake_final(confianca=0.7, calibrada=True)
    assert r['confianca_rotulo'] == 'calibrada'


def test_streak_reduz_e_nunca_dobra():
    r = stake_final(confianca=0.7, calibrada=True, mult_streak=0.5)
    assert r['stake'] == 0.5 and 'streak_reduz_metade' in r['motivos']
    with pytest.raises(ValueError):
        stake_final(confianca=0.7, calibrada=True, mult_streak=2.0)
    with pytest.raises(ValueError):
        stake_final(confianca=0.7, calibrada=True, mult_streak=0.0)


def test_limite_diario_vazio_sem_clamp():
    r = stake_final(confianca=0.7, calibrada=True, kelly_apto=True,
                    saldo=100000, perda_acumulada_usd=500, reservado_usd=3)
    assert r['stake'] == 5.0  # sem limite configurado = SEM clamp (14:42)


def test_limite_diario_configurado_clampa_e_zera():
    r = stake_final(confianca=0.7, calibrada=True, kelly_apto=True,
                    saldo=100000, limite_diario_usd=10,
                    perda_acumulada_usd=6, reservado_usd=1)
    assert r['stake'] == 3.0 and 'stake_clamp_limite_diario' in r['motivos']
    r = stake_final(confianca=0.7, calibrada=True, limite_diario_usd=10,
                    perda_acumulada_usd=10)
    assert r['stake'] == 0.0 and 'limite_diario_atingido' in r['motivos']


def test_entrada_invalida_fail_closed():
    for kw in ({'confianca': 'alta'}, {'confianca': 1.5},
               {'confianca': float('nan')}, {'confianca': 0.7,
                                             'calibrada': 'sim'}):
        with pytest.raises(ValueError):
            stake_final(**kw) if 'calibrada' in kw else stake_final(
                calibrada=True, **kw)
    with pytest.raises(ValueError):
        stake_final(confianca=0.7, calibrada=True, kelly_apto=True, saldo=-5)
    with pytest.raises(ValueError):
        stake_final(confianca=0.7, calibrada=True, limite_diario_usd=0)


def test_ordem_da_cadeia():
    # Kelly 5 -> tier metade 2.5 -> streak 1.25 -> clamp limite 1.0
    r = stake_final(confianca=0.60, calibrada=True, kelly_apto=True,
                    saldo=100000, mult_streak=0.5, limite_diario_usd=3,
                    perda_acumulada_usd=2)
    assert r['stake'] == 1.0
    assert r['motivos'] == ['base_kelly_limitado', 'tier_metade',
                            'streak_reduz_metade', 'stake_clamp_limite_diario']
