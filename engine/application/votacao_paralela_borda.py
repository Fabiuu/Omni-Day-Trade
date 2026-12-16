"""Votacao LLM multi-par em paralelo (item 1, concorrencia multi-par).

A votacao sequencial de um par por vez nao cabe o 2o par na janela da
borda: uma coleta de votos consome a maior parte do tempo entre o
ranking e o teto da borda, e o guard de prazo encerra a fila. Este
modulo vota os top-N do ranking em paralelo, reutilizando a primitiva
de coleta paralela (coleta_paralela_borda.coletar_top_n), com teto de
CONCORRENCIA (nao de posicoes): o requisito da versao final e sem
limite global de posicoes abertas, mantendo no maximo 1 posicao por
par e todas as protecoes configuradas (stake, limites de perda, HALT)
nos gates existentes. Este modulo so vota: nao compra, nao reserva,
nao despacha; gates/reserva/dispatch/politica multi-par seguem
intactos a jusante, consumindo os votos na ordem do ranking.

Semantica preservada em relacao a votacao sequencial:
- ordem do ranking preservada no resultado;
- par ocupado (contrato aberto) e pulado, nunca votado;
- par repetido na fila entra uma vez so (1 por par);
- erro/timeout de um par nao derruba os demais (isolamento por par);
- cancelamento externo propaga (compra em voo nunca e cancelada
  aqui: este modulo so vota, nao compra).

Contrato do chamador: `votar(symbol)` deve usar estado PROPRIO por
par (orchestrator/agentes/contextos do par). Estado compartilhado
mutavel entre pares (ex.: deadline global do cliente LLM, dicts de
fases/marcas do ciclo) nao pode ser escrito dentro de `votar` sem
isolamento, ou a concorrencia o corrompe. Ligado no pipeline da
borda: a onda dos pares pre-coletados vota em paralelo com prep e
estado proprios por par (deadline LLM por refcount, reconnect/sonda
serializados) e o consumo segue sequencial na ordem do ranking.
"""
import asyncio

from engine.application.coleta_paralela_borda import coletar_top_n


async def votar_top_n(simbolos, votar, *, ocupados=(),
                      max_concorrencia=3, limite=None, timeout_s=None):
    """Vota `votar(symbol)` em paralelo para os top-N de `simbolos`.

    Retorna dict {symbol: (status, valor)} na ordem do ranking, com
    status 'ok' | 'timeout' | 'erro'. `limite` corta a fila apos N
    pares elegiveis (cap de votacoes da borda); None = fila inteira,
    sem teto global de posicoes. `max_concorrencia` limita quantas
    votacoes rodam ao mesmo tempo; nao e teto de posicoes abertas.
    `timeout_s` (opcional) e o teto POR PAR: estouro vira
    ('timeout', None) so naquele par, sem derrubar os demais.
    Cancelamento externo propaga para todas as votacoes em voo.
    """
    if timeout_s is None:
        return await coletar_top_n(
            simbolos, votar, ocupados=ocupados,
            max_concorrencia=max_concorrencia, limite=limite)

    async def _votar_com_teto(sym):
        # wait_for: estouro levanta TimeoutError, isolado por par na
        # primitiva; cancelamento externo segue propagando.
        return await asyncio.wait_for(votar(sym), timeout=timeout_s)

    return await coletar_top_n(
        simbolos, _votar_com_teto, ocupados=ocupados,
        max_concorrencia=max_concorrencia, limite=limite)
