"""Guarda do plano por borda (ligacao 3B)."""
import inspect

from engine.data.plano_borda import plano_borda

# Pernas: A = EUR+USD-; B = GBP-USD+; T = EUR-GBP+  (sem conflito entre si)
A = {'symbol': 'frxEURUSD', 'direction': 'CALL', 'confianca': 0.8}
B = {'symbol': 'frxGBPUSD', 'direction': 'PUT', 'confianca': 0.7}
T = {'symbol': 'frxEURGBP', 'direction': 'PUT', 'confianca': 0.6}
C = [A, B, T]


def test_plano_aplicar_cadeia_por_contrato():
    p = plano_borda(C, [], calibrada=True)
    assert [q['symbol'] for q in p['planos']] == ['frxEURUSD', 'frxGBPUSD', 'frxEURGBP']
    assert [q['stake'] for q in p['planos']] == [1.0, 1.0, 0.5]
    assert not any(q['sombra'] for q in p['planos'])
    assert all(q['motivos'] for q in p['planos'])


def test_sombra_sem_stake_e_sem_cascata():
    s = {'symbol': 'frxUSDCHF', 'direction': 'CALL', 'confianca': 0.5}
    p = plano_borda([s, A], [], calibrada=True, limite_diario_usd=1.0,
                    regra20_ativa=True)
    ps = [q for q in p['planos'] if q['symbol'] == 'frxUSDCHF'][0]
    assert ps['sombra'] is True and ps['stake'] == 0.0
    assert [q for q in p['planos'] if q['symbol'] == 'frxEURUSD'][0]['stake'] == 1.0


def test_cascata_desconta_stakes_na_mesma_borda():
    p = plano_borda([A, B], [], calibrada=True, limite_diario_usd=1.5)
    assert p['planos'][0]['stake'] == 1.0
    assert p['planos'][1]['stake'] == 0.5
    assert p['planos'][1]['stake'] <= 1.5 - 1.0


def test_recusados_carregam_motivo_e_nao_entram_no_plano():
    p = plano_borda(C + [{'symbol': 'frxEURJPY', 'direction': 'CALL', 'confianca': 0.75}],
                    [], calibrada=True)
    assert len(p['planos']) == 3
    assert any(r['symbol'] == 'frxEURJPY' and r['motivo'] == 'perna_repetida'
               for r in p['recusados'])


def test_sintetico_nunca_entra_no_plano():
    p = plano_borda([{'symbol': 'R_100', 'direction': 'CALL', 'confianca': 0.99}],
                    [], calibrada=True)
    assert p['planos'] == []
    assert p['recusados'][0]['motivo'] == 'sintetico_proibido'


def test_1_por_par_no_plano():
    p = plano_borda([A, dict(A, direction='PUT')], [], calibrada=True)
    assert len(p['planos']) == 1 and p['planos'][0]['direction'] == 'CALL'


def test_streak_e_kelly_propagam_para_a_cadeia():
    p = plano_borda([A], [], calibrada=True, kelly_apto=True, saldo=2000.0,
                    mult_streak=0.5)
    assert p['planos'][0]['stake'] == 2.5
    assert any('streak' in m for m in p['planos'][0]['motivos'])


def test_caminho_unico_sem_conta_no_modulo():
    params = inspect.signature(plano_borda).parameters
    assert 'conta' not in params and 'demo' not in params and 'real' not in params
    from engine.data import plano_borda as m
    src = inspect.getsource(m).lower()
    assert 'binaria' not in src and 'broker' not in src
