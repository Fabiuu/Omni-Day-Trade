"""Onda 25 pares: orcamento minimo prioriza o topo do ranking.

Sem orcamento, pares do fim da fila arrancam sem tempo de fechar,
consomem LLM (burst/429) e caem em timeout. Com orcamento, quem nao
cabe nao chama fn; quem cabe fecha dentro do deadline."""
import asyncio

from engine.application.ciclo_deadline import onda_unica


def test_onda_25_orcamento_prioriza_topo_com_429():
    chamados = []

    async def votar(par):
        chamados.append(par)
        # Latencia + 429 simulado nos primeiros: alonga a chamada.
        await asyncio.sleep(0.30 if len(chamados) <= 6 else 0.10)
        return par

    pares = ['par%02d' % i for i in range(25)]
    res = asyncio.run(onda_unica(
        pares, votar, concorrencia=6, rate_intervalo_s=0.01,
        timeout_s=0.65, orcamento_minimo_item_s=0.25))
    ok = [p for p, (st, _) in res.items() if st == 'ok']
    timeout = [p for p, (st, _) in res.items() if st == 'timeout']
    # Topo fecha; cauda sem orcamento nem chama fn.
    assert ok[:6] == pares[:6]
    assert set(timeout) & set(chamados) == set()
    assert len(chamados) < 25
    assert list(res) == pares


def test_onda_sem_orcamento_comportamento_legado():
    async def fn(item):
        return item
    res = asyncio.run(onda_unica(['a', 'b'], fn, timeout_s=5))
    assert res == {'a': ('ok', 'a'), 'b': ('ok', 'b')}
