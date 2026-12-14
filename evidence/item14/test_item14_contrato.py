import pytest

from engine.application.candidatos_borda import montar_candidatos
from engine.application.reserva_plano import reservas_do_plano
from engine.data.plano_borda import plano_borda
from test_recorte_item14 import signal


def test_calibracao_precede_a_classificacao_e_sombra_nao_consume_limite():
    samples = [signal('GBPJPY', .8, 'trend'), signal('EURUSD', .7, 'sideways')]
    mapa = [dict(conf_ini=.7, conf_fim=.7, taxa=.62),
            dict(conf_ini=.8, conf_fim=.8, taxa=.81)]
    candidates = montar_candidatos(samples, mapa=mapa)
    result = plano_borda(**candidates, ativos=[], limite_diario_usd=1.0)
    reqs = reservas_do_plano(result['planos'], cycle_id='item14:calibracao')
    assert [(s['symbol'],s['stake']) for s in reqs['reservas']] == [('frxGBPJPY',1.0)]
    assert [s['symbol'] for s in reqs['sombras']] == ['frxEURUSD']
    assert 'mercado_lateral_sombra' in reqs['sombras'][0]['motivos']
    assert reqs['sombras'][0]['confianca'] == .62
    assert 'proposal_id' not in reqs['sombras'][0]


@pytest.mark.parametrize('raw,reason', [
    (signal('EURBTC',.60,'sideways'), 'simbolo_fora_do_universo'),
    (signal('EURUSD',True,'sideways'), 'candidato_invalido'),
    (signal('EURUSD',.60,'sideways','NO'), 'candidato_invalido'),
])
def test_entrada_invalida_nao_vira_sombra(raw, reason):
    output = plano_borda([raw], [], calibrada=False)
    assert not output['planos']
    assert [r['motivo'] for r in output['recusados']] == [reason]


def test_risco_ainda_limita_candidatos_efetivos():
    inputs = [signal('EURUSD',.95,'trend'),signal('EURCHF',.85,'trend'),
              signal('GBPJPY',.80,'trend'),signal('AUDCAD',.75,'trend'),
              signal('NZDJPY',.70,'trend')]
    result = plano_borda(inputs, [], calibrada=False)
    reqs = reservas_do_plano(result['planos'], cycle_id='item14:risco')
    assert [r['symbol'] for r in reqs['reservas']] == ['frxEURUSD','frxGBPJPY','frxAUDCAD']
    assert not reqs['sombras']
    assert {r['symbol']:r['motivo'] for r in result['recusados']} == {
        'frxEURCHF':'perna_repetida', 'frxNZDJPY':'teto_pares_borda'}
