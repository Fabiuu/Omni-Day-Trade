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

# Concorrencia da borda multi-par: teto de SIMULTANEIDADE (coleta e
# votacao), nunca teto de posicoes/pares. Com a pre-coleta limitada a
# 3 pares, a onda de votacao parava no 3o par e o resto da fila caia
# na coleta+voto sequencial (20-32s/par), estourando o teto da borda
# com 3-5 de 25 pares votando. No multi a pre-coleta cobre o universo
# inteiro da fila e a onda vota em paralelo com esta concorrencia;
# quorum/confianca/gates de entrada intactos a jusante.
CONCORRENCIA_COLETA_BORDA = 8
# Votacao: 4 (campo: onda de 8 nao fecha nos ~68s entre o fim da
# pre-coleta e o fallback; onda de 3 fechava. 4 e o maior tamanho
# com chance de fechar uma rodada e ainda chamar a proxima onda).
CONCORRENCIA_VOTACAO_BORDA = 4
PRE_COLETA_LEGADO = 3


def limite_pre_coleta(multi_par_ativo, tamanho_fila):
    """Quantos pares da fila entram na pre-coleta paralela da borda.

    Multi-par ligado = fila inteira (universo); desligado = legado 3
    (rollback serial byte-identico)."""
    if multi_par_ativo:
        return max(0, int(tamanho_fila))
    return min(PRE_COLETA_LEGADO, max(0, int(tamanho_fila)))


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
