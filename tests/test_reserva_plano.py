"""Guarda das reservas do plano por borda (ligacao 3B)."""
import pytest

from engine.application.reserva_plano import reservas_do_plano
from engine.data.plano_borda import plano_borda

A = {'symbol': 'frxEURUSD', 'direction': 'CALL', 'confianca': 0.8}
B = {'symbol': 'frxGBPUSD', 'direction': 'PUT', 'confianca': 0.7}
T = {'symbol': 'frxEURGBP', 'direction': 'PUT', 'confianca': 0.6}
S = {'symbol': 'frxUSDCHF', 'direction': 'CALL', 'confianca': 0.5}


def _planos(cands):
    return plano_borda(cands, [], calibrada=True,
                       regra20_ativa=True)['planos']


def test_reserva_por_aprovado_com_vinculo_ciclo_simbolo():
    r = reservas_do_plano(_planos([A, B, T]), cycle_id='c2026-11-30-001')
    assert [q['proposal_id'] for q in r['reservas']] == [
        'c2026-11-30-001:frxEURUSD', 'c2026-11-30-001:frxGBPUSD',
        'c2026-11-30-001:frxEURGBP']
    assert [q['stake'] for q in r['reservas']] == [1.0, 1.0, 0.5]
    assert r['sombras'] == []


def test_sombra_nunca_gera_reserva():
    r = reservas_do_plano(_planos([S, A]), cycle_id='c1')
    assert [q['symbol'] for q in r['reservas']] == ['frxEURUSD']
    assert [q['symbol'] for q in r['sombras']] == ['frxUSDCHF']
    assert 'proposal_id' not in r['sombras'][0]


def test_ordem_de_prioridade_preservada():
    r = reservas_do_plano(_planos([T, A, B]), cycle_id='c1')
    assert [q['symbol'] for q in r['reservas']] == ['frxEURUSD', 'frxGBPUSD', 'frxEURGBP']


def test_par_duplicado_qualquer_direcao_gera_reservas():
    planos = [{'symbol': 'frxEURUSD', 'direction': 'CALL', 'stake': 1.0, 'motivos': []},
              {'symbol': 'frxEURUSD', 'direction': 'PUT', 'stake': 1.0, 'motivos': []}]
    r = reservas_do_plano(planos, cycle_id='c1')
    assert [q['direction'] for q in r['reservas']] == ['CALL', 'PUT']
    assert len({q['proposal_id'] for q in r['reservas']}) == 2


def test_cycle_id_invalido_recusa():
    for cid in ('', None, 7, 'ciclo com espaco', 'x' * 65):
        with pytest.raises(ValueError, match='cycle_id_invalido'):
            reservas_do_plano([], cycle_id=cid)


def test_stake_zero_ou_ausente_vai_para_sombra_registro():
    planos = [{'symbol': 'frxEURUSD', 'direction': 'CALL', 'stake': 0.0, 'motivos': ['limite_diario_atingido']}]
    r = reservas_do_plano(planos, cycle_id='c1')
    assert r['reservas'] == [] and len(r['sombras']) == 1


def test_plano_vazio():
    assert reservas_do_plano([], cycle_id='c1') == {'reservas': [], 'sombras': []}


def test_empilha_mesmo_par_mesma_direcao_na_mesma_borda():
    # Sem teto por par: 2 candidatos do mesmo par na mesma direcao
    # na mesma borda viram 2 reservas com proposal_id unico.
    planos = _planos([A, dict(A, confianca=0.9)])
    r = reservas_do_plano(planos, cycle_id='c1')
    assert [q['symbol'] for q in r['reservas']] == ['frxEURUSD'] * 2
    assert [q['proposal_id'] for q in r['reservas']] == [
        'c1:frxEURUSD', 'c1:frxEURUSD:2']
    assert r['sombras'] == []


def test_empilha_tres_no_mesmo_par_sem_teto():
    planos = [{'symbol': 'frxEURUSD', 'direction': 'CALL',
               'stake': 1.0, 'motivos': []}] * 3
    r = reservas_do_plano(planos, cycle_id='c1')
    assert len(r['reservas']) == 3
    assert len({q['proposal_id'] for q in r['reservas']}) == 3
