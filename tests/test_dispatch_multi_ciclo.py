"""Guarda do orquestrador do ciclo multi-par (ligacao 3B)."""
import pytest

from engine.application.dispatch_multi_ciclo import executar_borda

A = {'symbol': 'frxEURUSD', 'direction': 'CALL', 'confianca': 0.8}
B = {'symbol': 'frxGBPUSD', 'direction': 'PUT', 'confianca': 0.7}
T = {'symbol': 'frxEURGBP', 'direction': 'PUT', 'confianca': 0.6}
S = {'symbol': 'frxUSDCHF', 'direction': 'CALL', 'confianca': 0.5}


def test_cadeia_completa_candidatos_ate_execucao():
    aplicadas = []
    out = executar_borda([A, B, T], [], cycle_id='c1', calibrada=True,
                         gate=lambda: None,
                         aplicar=lambda r: aplicadas.append(r['proposal_id']))
    assert aplicadas == ['c1:frxEURUSD', 'c1:frxGBPUSD', 'c1:frxEURGBP']
    assert out['execucao']['bloqueadas'] == []
    assert len(out['reservas']) == 3 and out['sombras'] == []


def test_sombra_registrada_antes_de_qualquer_reserva():
    ordem = []
    out = executar_borda([S, A], [], cycle_id='c1', calibrada=True,
                         regra20_ativa=True,
                         gate=lambda: None,
                         aplicar=lambda r: ordem.append('reserva:%s' % r['symbol']),
                         registrar_sombra=lambda s: ordem.append('sombra:%s' % s['symbol']))
    assert ordem == ['sombra:frxUSDCHF', 'reserva:frxEURUSD']
    assert out['sombras'][0]['cycle_id'] == 'c1'
    assert [q['symbol'] for q in out['plano'] if q['sombra']] == ['frxUSDCHF']


def test_pausar_no_meio_barra_so_as_seguintes():
    aplicadas = []
    estados = iter([None, 'pausado'])
    out = executar_borda([A, B, T], [], cycle_id='c1', calibrada=True,
                         gate=lambda: next(estados, 'pausado'),
                         aplicar=lambda r: aplicadas.append(r['symbol']))
    assert aplicadas == ['frxEURUSD']
    assert [b['reserva']['symbol'] for b in out['execucao']['bloqueadas']] == [
        'frxGBPUSD', 'frxEURGBP']


def test_recusados_e_sombras_nao_viram_reserva():
    out = executar_borda([A, B, T, S, dict(A, direction='PUT')], [],
                         cycle_id='c1', calibrada=True, gate=lambda: None,
                         aplicar=lambda r: None,
                         registrar_sombra=lambda s: None)
    assert len(out['reservas']) == 2
    # USDCHF (0.5) fica fora por perna repetida (USD, item 16) e o
    # duplicado EURUSD PUT por 1-por-par: sem teto numerico, recusados
    # com motivo auditavel, nunca reserva nem sombra.
    assert out['sombras'] == []
    simb = {r['symbol']: r['motivo'] for r in out['recusados']}
    assert simb['frxUSDCHF'] == 'perna_repetida'
    assert sum(1 for r in out['recusados'] if r['symbol'] == 'frxEURUSD') == 0


def test_cycle_id_obrigatorio():
    with pytest.raises(ValueError, match='cycle_id_invalido'):
        executar_borda([A], [], cycle_id='', calibrada=True,
                       gate=lambda: None, aplicar=lambda r: None)


def test_sintetico_nao_chega_a_reserva():
    aplicadas = []
    out = executar_borda([{'symbol': 'R_100', 'direction': 'CALL', 'confianca': 0.99}],
                         [], cycle_id='c1', calibrada=True, gate=lambda: None,
                         aplicar=lambda r: aplicadas.append(r))
    assert aplicadas == [] and out['reservas'] == []
    assert out['recusados'][0]['motivo'] == 'sintetico_proibido'


def test_empilha_mesmo_par_mesma_direcao_na_mesma_borda():
    # Regra vigente: sem teto por par, so direcao oposta bloqueia.
    # 2 candidatos do mesmo par/direcao na mesma borda executam os 2.
    aplicadas = []
    out = executar_borda([A, dict(A, confianca=0.9)],
                         [{'symbol': 'frxEURUSD', 'direction': 'CALL'}],
                         cycle_id='c1', calibrada=True,
                         gate=lambda: None,
                         aplicar=lambda r: aplicadas.append(r['proposal_id']))
    assert aplicadas == ['c1:frxEURUSD', 'c1:frxEURUSD:2']
    assert out['recusados'] == []
