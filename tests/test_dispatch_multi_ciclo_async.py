"""Guarda das variantes async da ligacao 3B (runner): mesma
invariante do sync - gate (PAUSAR + limite diario) re-lido DENTRO do
loop, por contrato, imediatamente antes de cada compra (ordem
o dono/assistente: pausa entre a 1a e a 2a compra barra so as
seguintes; limite diario quase atingido re-lido a cada compra)."""
import pytest

from engine.application.dispatch_multi_ciclo import executar_borda_async
from engine.application.execucao_plano import executar_reservas_async

A = {'symbol': 'frxEURUSD', 'direction': 'CALL', 'confianca': 0.8}
B = {'symbol': 'frxGBPUSD', 'direction': 'PUT', 'confianca': 0.7}
T = {'symbol': 'frxEURGBP', 'direction': 'PUT', 'confianca': 0.6}


def _reservas(n=3):
    return [{'symbol': 'frxP%d' % i, 'direction': 'CALL', 'stake': 1.0,
             'proposal_id': 'c1:frxP%d' % i, 'motivos': []}
            for i in range(n)]


@pytest.mark.asyncio
async def test_cadeia_async_completa_em_ordem():
    aplicadas = []
    async def aplicar(r):
        aplicadas.append(r['proposal_id'])
    out = await executar_borda_async([A, B, T], [], cycle_id='c1',
                                     calibrada=True, gate=lambda: None,
                                     aplicar=aplicar)
    assert aplicadas == ['c1:frxEURUSD', 'c1:frxGBPUSD', 'c1:frxEURGBP']
    assert out['execucao']['bloqueadas'] == []


@pytest.mark.asyncio
async def test_pausa_entre_primeira_e_segunda_barra_so_as_seguintes():
    # PAUSAR aparece DEPOIS da 1a compra (efeito do proprio aplicador):
    # o gate tem que ser re-lido antes da 2a - se fosse lido so na
    # entrada, as 3 passariam.
    aplicadas = []
    pausado = {'on': False}
    def gate():
        return 'pausado' if pausado['on'] else None
    async def aplicar(r):
        aplicadas.append(r['symbol'])
        pausado['on'] = True  # operador pausa apos a 1a compra
    out = await executar_reservas_async(_reservas(), gate=gate,
                                        aplicar=aplicar)
    assert aplicadas == ['frxP0']
    assert [b['reserva']['symbol'] for b in out['bloqueadas']] == [
        'frxP1', 'frxP2']
    assert all(b['motivo'] == 'pausado' for b in out['bloqueadas'])
    assert out['gate_chamadas'] == 2  # re-lido antes da 2a; nao chega na 3a


@pytest.mark.asyncio
async def test_limite_diario_relido_a_cada_compra_cascata():
    # Limite diario quase atingido: a 1a compra consome o restante; o
    # gate re-le o estado ANTES da 2a e barra em cascata (essa e todas
    # as seguintes com o mesmo motivo).
    aplicadas = []
    estado = {'perda_reservada': 90.0}
    LIMITE = 100.0
    def gate():
        if estado['perda_reservada'] >= LIMITE:
            return 'limite_diario_atingido'
        return None
    async def aplicar(r):
        aplicadas.append(r['symbol'])
        estado['perda_reservada'] += r['stake'] * 15  # cruza o limite
    out = await executar_reservas_async(_reservas(), gate=gate,
                                        aplicar=aplicar)
    assert aplicadas == ['frxP0']
    assert [b['reserva']['symbol'] for b in out['bloqueadas']] == [
        'frxP1', 'frxP2']
    assert {b['motivo'] for b in out['bloqueadas']} == {
        'limite_diario_atingido'}


@pytest.mark.asyncio
async def test_sombra_registrada_antes_de_qualquer_compra_async():
    S = {'symbol': 'frxUSDCHF', 'direction': 'CALL', 'confianca': 0.5}
    ordem = []
    async def aplicar(r):
        ordem.append('reserva:%s' % r['symbol'])
    out = await executar_borda_async(
        [S, A], [], cycle_id='c1', calibrada=True, regra20_ativa=True,
        gate=lambda: None,
        aplicar=aplicar,
        registrar_sombra=lambda s: ordem.append('sombra:%s' % s['symbol']))
    assert ordem == ['sombra:frxUSDCHF', 'reserva:frxEURUSD']
    assert out['sombras'][0]['cycle_id'] == 'c1'
