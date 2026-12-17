"""Coleta paralela top-N da borda (item 1, concorrencia multi-par).

A coleta sequencial de um par por vez nao cabe o 2o par na janela da
borda: uma coleta consome a maior parte do tempo entre o ranking e o
teto E-8, e o guard de prazo encerra a fila. Este modulo coleta os
top-N do ranking em paralelo, com teto de CONCORRENCIA (nao de
posicoes): o requisito da versao final e sem limite global de posicoes
abertas, sem teto por par (empilhar mesma direcao) e todas as protecoes
configuradas (stake, limites de perda, HALT) nos gates existentes.

Semantica preservada em relacao a coleta sequencial:
- ordem do ranking preservada no resultado;
- par ocupado (contrato aberto) e pulado, nunca coletado;
- par repetido na fila entra uma vez so por borda;
- erro/timeout de um par nao derruba os demais (isolamento por par);
- cancelamento externo propaga (compra em voo nunca e cancelada
  aqui: este modulo so coleta, nao compra).
"""
import asyncio


async def coletar_top_n(simbolos, coletar, *, ocupados=(),
                        max_concorrencia=4, limite=None):
    """Coleta `coletar(symbol)` em paralelo para os top-N de `simbolos`.

    Retorna dict {symbol: (status, valor)} na ordem do ranking, com
    status 'ok' | 'timeout' | 'erro'. `limite` corta a fila apos N
    pares elegiveis (cap de coletas da borda); None = fila inteira.
    `max_concorrencia` limita quantas coletas rodam ao mesmo tempo;
    nao e teto de posicoes abertas.
    """
    ocupados = set(ocupados or ())
    fila = []
    vistos = set()
    for s in simbolos or ():
        if s in vistos or s in ocupados:
            continue
        vistos.add(s)
        fila.append(s)
        if limite is not None and len(fila) >= limite:
            break
    if not fila:
        return {}
    sem = asyncio.Semaphore(max(1, int(max_concorrencia)))

    async def _um(sym):
        async with sem:
            try:
                return sym, ('ok', await coletar(sym))
            except asyncio.CancelledError:
                raise
            except asyncio.TimeoutError:
                return sym, ('timeout', None)
            except Exception as exc:  # isolamento por par
                return sym, ('erro', exc)

    resultados = await asyncio.gather(*[_um(s) for s in fila])
    por_simbolo = dict(resultados)
    return {s: por_simbolo[s] for s in fila}
