"""Testes table-driven do criterio puro de desligamento (F3, fase 0).

Sem DB, sem env, sem IO: a funcao e pura. Cobre limites (30 ops / 3 dias),
sem-baseline, performance melhor/igual/pior e entradas invalidas
(fail-closed via ValueError).
"""
import pytest

from engine.storage.criterio_desligar import (
    MIN_DIAS,
    MIN_OPS,
    avalia_criterio_desligar,
)


# (caso, kwargs, decisao esperada)
CASOS = [
    # amostra insuficiente: poucas ops E poucos dias, mesmo pior
    ('poucas_ops_poucos_dias_pior',
     dict(n_ops_flag=10, dias_flag=1, n_ops_baseline=50,
          taxa_acerto_flag=0.30, taxa_acerto_baseline=0.60),
     'amostra_insuficiente'),
    # limite exato de ops: 30 ops pior -> desligar
    ('limite_30_ops_pior',
     dict(n_ops_flag=MIN_OPS, dias_flag=1, n_ops_baseline=50,
          taxa_acerto_flag=0.40, taxa_acerto_baseline=0.60),
     'desligar'),
    # 29 ops nao basta
    ('29_ops_pior',
     dict(n_ops_flag=MIN_OPS - 1, dias_flag=2, n_ops_baseline=50,
          taxa_acerto_flag=0.40, taxa_acerto_baseline=0.60),
     'amostra_insuficiente'),
    # limite exato de dias: 3 dias pior -> desligar
    ('limite_3_dias_pior',
     dict(n_ops_flag=5, dias_flag=MIN_DIAS, n_ops_baseline=50,
          taxa_acerto_flag=0.40, taxa_acerto_baseline=0.60),
     'desligar'),
    # 2 dias nao basta
    ('2_dias_pior',
     dict(n_ops_flag=5, dias_flag=MIN_DIAS - 1, n_ops_baseline=50,
          taxa_acerto_flag=0.40, taxa_acerto_baseline=0.60),
     'amostra_insuficiente'),
    # amostra suficiente mas performance MELHOR -> manter
    ('suficiente_melhor',
     dict(n_ops_flag=40, dias_flag=4, n_ops_baseline=50,
          taxa_acerto_flag=0.65, taxa_acerto_baseline=0.60),
     'manter'),
    # amostra suficiente e performance IGUAL -> manter (pior e estrito)
    ('suficiente_igual',
     dict(n_ops_flag=40, dias_flag=4, n_ops_baseline=50,
          taxa_acerto_flag=0.60, taxa_acerto_baseline=0.60),
     'manter'),
    # amostra suficiente e pior -> desligar
    ('suficiente_pior',
     dict(n_ops_flag=40, dias_flag=4, n_ops_baseline=50,
          taxa_acerto_flag=0.55, taxa_acerto_baseline=0.60),
     'desligar'),
    # sem baseline comparavel -> nunca desliga no escuro
    ('sem_baseline',
     dict(n_ops_flag=100, dias_flag=10, n_ops_baseline=0,
          taxa_acerto_flag=0.10, taxa_acerto_baseline=0.60),
     'amostra_insuficiente'),
    # EV decide quando ambos informados: taxa igual, EV pior -> desligar
    ('ev_pior_taxa_igual',
     dict(n_ops_flag=40, dias_flag=4, n_ops_baseline=50,
          taxa_acerto_flag=0.60, taxa_acerto_baseline=0.60,
          ev_flag=-0.05, ev_baseline=0.10),
     'desligar'),
    # EV melhor com taxa pior: EV manda -> manter
    ('ev_melhor_taxa_pior',
     dict(n_ops_flag=40, dias_flag=4, n_ops_baseline=50,
          taxa_acerto_flag=0.55, taxa_acerto_baseline=0.60,
          ev_flag=0.20, ev_baseline=0.10),
     'manter'),
]

CASOS_INVALIDOS = [
    ('ops_negativas', dict(n_ops_flag=-1, dias_flag=1, n_ops_baseline=50,
                           taxa_acerto_flag=0.5, taxa_acerto_baseline=0.5)),
    ('dias_negativos', dict(n_ops_flag=1, dias_flag=-1, n_ops_baseline=50,
                            taxa_acerto_flag=0.5, taxa_acerto_baseline=0.5)),
    ('baseline_negativo', dict(n_ops_flag=1, dias_flag=1, n_ops_baseline=-1,
                               taxa_acerto_flag=0.5, taxa_acerto_baseline=0.5)),
    ('taxa_acima_de_1', dict(n_ops_flag=40, dias_flag=4, n_ops_baseline=50,
                             taxa_acerto_flag=1.1, taxa_acerto_baseline=0.5)),
    ('taxa_negativa', dict(n_ops_flag=40, dias_flag=4, n_ops_baseline=50,
                           taxa_acerto_flag=-0.1, taxa_acerto_baseline=0.5)),
    ('taxa_nan', dict(n_ops_flag=40, dias_flag=4, n_ops_baseline=50,
                      taxa_acerto_flag=float('nan'), taxa_acerto_baseline=0.5)),
    ('ev_infinito', dict(n_ops_flag=40, dias_flag=4, n_ops_baseline=50,
                         taxa_acerto_flag=0.5, taxa_acerto_baseline=0.5,
                         ev_flag=float('inf'), ev_baseline=0.1)),
    ('ops_bool', dict(n_ops_flag=True, dias_flag=1, n_ops_baseline=50,
                      taxa_acerto_flag=0.5, taxa_acerto_baseline=0.5)),
]


@pytest.mark.parametrize('caso,kwargs,decisao_esperada', CASOS,
                         ids=[c[0] for c in CASOS])
def test_criterio_tabela(caso, kwargs, decisao_esperada):
    r = avalia_criterio_desligar(**kwargs)
    assert r['decisao'] == decisao_esperada
    if decisao_esperada == 'desligar':
        assert r['aviso'] and 'DESLIGAR' in r['aviso']
        assert 'OK do dono' in r['aviso']
    else:
        assert r['aviso'] is None
    assert r['motivo']


@pytest.mark.parametrize('caso,kwargs', CASOS_INVALIDOS,
                         ids=[c[0] for c in CASOS_INVALIDOS])
def test_criterio_entrada_invalida(caso, kwargs):
    with pytest.raises(ValueError):
        avalia_criterio_desligar(**kwargs)


def test_aviso_carrega_flag_e_segmento():
    r = avalia_criterio_desligar(
        n_ops_flag=35, dias_flag=1, n_ops_baseline=60,
        taxa_acerto_flag=0.40, taxa_acerto_baseline=0.60,
        ev_flag=-0.10, ev_baseline=0.05,
        flag='ODT_FLAG_ENABLE_QUORUM_CHECK', segmento='frxEURUSD:09:CALL:all')
    assert r['decisao'] == 'desligar'
    assert 'ODT_FLAG_ENABLE_QUORUM_CHECK' in r['aviso']
    assert 'frxEURUSD:09:CALL:all' in r['aviso']


def test_limites_customizados():
    r = avalia_criterio_desligar(
        n_ops_flag=5, dias_flag=1, n_ops_baseline=50,
        taxa_acerto_flag=0.40, taxa_acerto_baseline=0.60,
        min_ops=5, min_dias=3)
    assert r['decisao'] == 'desligar'
