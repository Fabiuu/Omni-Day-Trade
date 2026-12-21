"""Issue 61 item 11: selecao EV 15min ligada no dispatch multi.

Coleta pre-staging (payout TOTAL + duration_s=900) vira a prioridade
do dispatch: melhor EV compra primeiro e vence disputa de perna.
Duvida (payout/duracao ausente ou invalida) recusa SO o candidato.
Symbol/direction nunca trocam (pacote staged/evidence binding
intactos). EV <= 0 nao bloqueia: vai por ultimo, sombra/stake seguem
da cadeia/regra 20. Sem coleta nenhuma, legado identico.
"""
import pytest

from engine.application.candidatos_borda import montar_candidatos
from engine.application.dispatch_multi_ciclo import (
    executar_borda, executar_borda_async)
from engine.data.plano_borda import plano_borda

# EURUSD CALL conf 0.8 payout 1.7 -> EV 0.36
A = {'symbol': 'frxEURUSD', 'direction': 'CALL', 'confianca': 0.8,
     'payout': 1.7, 'duration_s': 900}
# GBPUSD CALL conf 0.7 payout 2.0 -> EV 0.40 (melhor EV, menor conf;
# perna USD- repetida com A: so um dos dois compra)
B = {'symbol': 'frxGBPUSD', 'direction': 'CALL', 'confianca': 0.7,
     'payout': 2.0, 'duration_s': 900}
# GBPUSD PUT conf 0.5 payout 1.8 -> EV -0.10 (sem perna repetida com A)
C = {'symbol': 'frxGBPUSD', 'direction': 'PUT', 'confianca': 0.5,
     'payout': 1.8, 'duration_s': 900}


def _rodar(candidatos):
    aplicadas = []
    out = executar_borda(candidatos, [], cycle_id='c1', calibrada=True,
                         gate=lambda: None,
                         aplicar=lambda r: aplicadas.append(r))
    return out, aplicadas


def test_melhor_ev_vence_disputa_de_perna_no_dispatch():
    out, aplicadas = _rodar([A, B])
    assert [r['symbol'] for r in aplicadas] == ['frxGBPUSD', 'frxEURUSD']
    # vinculo cycle_id+symbol intacto, sem troca de par/direcao
    assert aplicadas[0]['proposal_id'] == 'c1:frxGBPUSD'
    assert aplicadas[0]['direction'] == 'CALL'
    assert out['ev_15min']['selecionado'] == 'frxGBPUSD'
    assert out['ev_15min']['ranking'] == ['frxGBPUSD', 'frxEURUSD']
    assert abs(out['ev_15min']['ev'] - 0.40) < 1e-12
    rec = {r['symbol']: r['motivo'] for r in out['recusados']}
    assert rec == {}
    assert out['plano'][0]['ev'] == pytest.approx(0.40)
    assert out['plano'][0]['payout'] == 2.0
    assert out['plano'][0]['duration_s'] == 900


def test_sem_coleta_legado_por_confianca_e_sem_ev():
    legado = [{k: v for k, v in c.items()
               if k not in ('payout', 'duration_s')} for c in (A, B)]
    out, aplicadas = _rodar(legado)
    assert [r['symbol'] for r in aplicadas] == ['frxEURUSD', 'frxGBPUSD']
    assert out['ev_15min'] is None
    assert 'ev' not in out['plano'][0]


def test_ev_nao_positivo_vai_por_ultimo_sem_bloquear():
    out, aplicadas = _rodar([C, A])
    assert [r['symbol'] for r in aplicadas] == ['frxEURUSD', 'frxGBPUSD']
    assert out['ev_15min']['selecionado'] == 'frxEURUSD'


def test_duvida_recusa_so_o_candidato():
    sem_payout = {'symbol': 'frxUSDJPY', 'direction': 'CALL',
                  'confianca': 0.9, 'payout': None, 'duration_s': 900}
    duracao_errada = {'symbol': 'frxAUDUSD', 'direction': 'PUT',
                      'confianca': 0.9, 'payout': 1.9, 'duration_s': 300}
    sem_coleta = {'symbol': 'frxNZDUSD', 'direction': 'CALL',
                  'confianca': 0.9}
    out, aplicadas = _rodar([sem_payout, duracao_errada, sem_coleta, A])
    assert [r['symbol'] for r in aplicadas] == ['frxEURUSD']
    rec = {r['symbol']: r['motivo'] for r in out['recusados']}
    assert rec['frxUSDJPY'] == 'ev_payout_invalido'
    assert rec['frxAUDUSD'] == 'ev_duracao_nao_15min'
    assert rec['frxNZDUSD'] == 'ev_duracao_nao_15min'


def test_todos_invalidos_nenhum_dispatch():
    out, aplicadas = _rodar([dict(A, payout='alto')])
    assert aplicadas == [] and out['reservas'] == []
    assert out['ev_15min']['motivo'] == 'sem_candidato_valido'
    assert out['ev_15min']['selecionado'] is None


def test_montar_candidatos_repassa_coleta_verbatim():
    r = montar_candidatos(
        [{'symbol': 'frxEURUSD', 'direction': 'CALL', 'confianca': 0.8,
          'payout': None, 'duration_s': 900},
         {'symbol': 'frxGBPUSD', 'direction': 'PUT', 'confianca': 0.7}],
        mapa=None)
    assert r['candidatos'][0]['payout'] is None
    assert r['candidatos'][0]['duration_s'] == 900
    assert 'payout' not in r['candidatos'][1]


def test_plano_empate_ev_deterministico():
    p = plano_borda([dict(B, payout=1.7, confianca=0.8), A], [],
                    calibrada=True)
    # EV/payout/confianca iguais: ordem (symbol, direction) da pura;
    # perna repetida deixa so o primeiro do ranking.
    assert p['ev_15min']['ranking'] == ['frxEURUSD', 'frxGBPUSD']
    assert [q['symbol'] for q in p['planos']] == ['frxEURUSD', 'frxGBPUSD']


@pytest.mark.asyncio
async def test_async_mesma_prioridade_ev():
    aplicadas = []

    async def aplicar(r):
        aplicadas.append(r['symbol'])

    out = await executar_borda_async([A, B], [], cycle_id='c1',
                                     calibrada=True, gate=lambda: None,
                                     aplicar=aplicar)
    assert aplicadas == ['frxGBPUSD', 'frxEURUSD']
    assert out['ev_15min']['selecionado'] == 'frxGBPUSD'
