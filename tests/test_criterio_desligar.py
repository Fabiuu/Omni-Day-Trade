"""Testes table-driven do criterio puro de desligamento (F3, fase 0).

Sem DB, sem env, sem IO: a funcao e pura. Cobre limites (30 ops / 3 dias),
sem-baseline, margem estatistica (K erros-padrao, default 1): levemente
pior = mantem ligada; claramente pior = desliga; parametro de margem;
entradas invalidas (fail-closed via ValueError).
"""
import pytest

from engine.storage.criterio_desligar import (
    MIN_DIAS,
    MIN_OPS,
    avalia_criterio_desligar,
)


# (caso, kwargs, decisao esperada)
CASOS = [
    # amostra insuficiente: poucas ops E poucos dias, mesmo muito pior
    ('poucas_ops_poucos_dias_pior',
     dict(n_ops_flag=10, dias_flag=1, n_ops_baseline=50,
          taxa_acerto_flag=0.10, taxa_acerto_baseline=0.60),
     'amostra_insuficiente'),
    # 29 ops e 2 dias nao bastam
    ('29_ops_2_dias_pior',
     dict(n_ops_flag=MIN_OPS - 1, dias_flag=MIN_DIAS - 1, n_ops_baseline=50,
          taxa_acerto_flag=0.10, taxa_acerto_baseline=0.60),
     'amostra_insuficiente'),
    # limite exato: 3 dias com amostra pequena mas claramente pior
    ('limite_3_dias_claramente_pior',
     dict(n_ops_flag=5, dias_flag=MIN_DIAS, n_ops_baseline=50,
          taxa_acerto_flag=0.0, taxa_acerto_baseline=0.60),
     'desligar'),
    # MARGEM: levemente pior com 30 ops (55% vs 56%) = ruido, MANTEM
    ('levemente_pior_30_ops_mantem',
     dict(n_ops_flag=MIN_OPS, dias_flag=1, n_ops_baseline=300,
          taxa_acerto_flag=0.55, taxa_acerto_baseline=0.56),
     'manter'),
    # MARGEM: claramente pior com 30 ops (40% vs 60%) = desliga
    ('claramente_pior_30_ops_desliga',
     dict(n_ops_flag=MIN_OPS, dias_flag=1, n_ops_baseline=300,
          taxa_acerto_flag=0.40, taxa_acerto_baseline=0.60),
     'desligar'),
    # amostra grande torna a mesma diferenca significativa
    ('levemente_pior_amostra_grande_desliga',
     dict(n_ops_flag=5000, dias_flag=1, n_ops_baseline=5000,
          taxa_acerto_flag=0.55, taxa_acerto_baseline=0.56),
     'desligar'),
    # suficiente e MELHOR -> manter
    ('suficiente_melhor',
     dict(n_ops_flag=40, dias_flag=4, n_ops_baseline=50,
          taxa_acerto_flag=0.65, taxa_acerto_baseline=0.60),
     'manter'),
    # suficiente e IGUAL -> manter (diff 0 nao passa da margem)
    ('suficiente_igual',
     dict(n_ops_flag=40, dias_flag=4, n_ops_baseline=50,
          taxa_acerto_flag=0.60, taxa_acerto_baseline=0.60),
     'manter'),
    # sem baseline comparavel -> nunca desliga no escuro
    ('sem_baseline',
     dict(n_ops_flag=100, dias_flag=10, n_ops_baseline=0,
          taxa_acerto_flag=0.10, taxa_acerto_baseline=0.60),
     'amostra_insuficiente'),
    # EV com desvio: claramente pior -> desliga (diff .15 > se .079)
    ('ev_claramente_pior_com_desvio',
     dict(n_ops_flag=40, dias_flag=4, n_ops_baseline=50,
          taxa_acerto_flag=0.60, taxa_acerto_baseline=0.60,
          ev_flag=-0.05, ev_baseline=0.10, ev_std_flag=0.50),
     'desligar'),
    # EV com desvio: levemente pior (diff .01 < se .079) -> manter
    ('ev_levemente_pior_com_desvio',
     dict(n_ops_flag=40, dias_flag=4, n_ops_baseline=50,
          taxa_acerto_flag=0.60, taxa_acerto_baseline=0.60,
          ev_flag=0.09, ev_baseline=0.10, ev_std_flag=0.50),
     'manter'),
    # EV SEM desvio cai no binomial do acerto (ordem vigente)
    ('ev_sem_desvio_usa_binomial',
     dict(n_ops_flag=MIN_OPS, dias_flag=1, n_ops_baseline=300,
          taxa_acerto_flag=0.55, taxa_acerto_baseline=0.56,
          ev_flag=-0.01, ev_baseline=0.10),
     'manter'),
    # EV melhor -> manter
    ('ev_melhor',
     dict(n_ops_flag=40, dias_flag=4, n_ops_baseline=50,
          taxa_acerto_flag=0.55, taxa_acerto_baseline=0.60,
          ev_flag=0.20, ev_baseline=0.10, ev_std_flag=0.50),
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
    ('ev_std_negativo', dict(n_ops_flag=40, dias_flag=4, n_ops_baseline=50,
                             taxa_acerto_flag=0.5, taxa_acerto_baseline=0.5,
                             ev_flag=0.0, ev_baseline=0.1, ev_std_flag=-0.5)),
    ('k_negativo', dict(n_ops_flag=40, dias_flag=4, n_ops_baseline=50,
                        taxa_acerto_flag=0.4, taxa_acerto_baseline=0.6,
                        k_erros_padrao=-1.0)),
    ('k_nan', dict(n_ops_flag=40, dias_flag=4, n_ops_baseline=50,
                   taxa_acerto_flag=0.4, taxa_acerto_baseline=0.6,
                   k_erros_padrao=float('nan'))),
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


def test_aviso_carrega_flag_segmento_e_margem():
    r = avalia_criterio_desligar(
        n_ops_flag=35, dias_flag=1, n_ops_baseline=300,
        taxa_acerto_flag=0.30, taxa_acerto_baseline=0.60,
        flag='ODT_FLAG_ENABLE_QUORUM_CHECK', segmento='frxEURUSD:09:CALL:all')
    assert r['decisao'] == 'desligar'
    assert 'ODT_FLAG_ENABLE_QUORUM_CHECK' in r['aviso']
    assert 'frxEURUSD:09:CALL:all' in r['aviso']
    assert 'se ' in r['aviso'] and 'k ' in r['aviso']


def test_margem_parametrizada():
    # diff .05 com 40 ops: se ~.078 -> k=1 mantem, k=0.5 desliga
    base = dict(n_ops_flag=40, dias_flag=4, n_ops_baseline=500,
                taxa_acerto_flag=0.55, taxa_acerto_baseline=0.60)
    assert avalia_criterio_desligar(**base)['decisao'] == 'manter'
    assert avalia_criterio_desligar(k_erros_padrao=0.5,
                                    **base)['decisao'] == 'desligar'


def test_limites_customizados():
    r = avalia_criterio_desligar(
        n_ops_flag=5, dias_flag=1, n_ops_baseline=500,
        taxa_acerto_flag=0.0, taxa_acerto_baseline=0.60,
        min_ops=5, min_dias=3)
    assert r['decisao'] == 'desligar'
