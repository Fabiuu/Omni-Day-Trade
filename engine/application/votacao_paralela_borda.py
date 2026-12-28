"""Votacao LLM multi-par em paralelo (item 1, concorrencia multi-par).

A votacao sequencial de um par por vez nao cabe o 2o par na janela da
borda: uma coleta de votos consome a maior parte do tempo entre o
ranking e o teto da borda, e o guard de prazo encerra a fila. Este
modulo vota os top-N do ranking em paralelo, reutilizando a primitiva
de coleta paralela (coleta_paralela_borda.coletar_top_n), com teto de
CONCORRENCIA (nao de posicoes): o requisito da versao final e sem
limite global nem por par e todas as protecoes configuradas (stake, limites de perda, HALT)
nos gates existentes. Este modulo so vota: nao compra, nao reserva,
nao despacha; gates/reserva/dispatch/politica multi-par seguem
intactos a jusante, consumindo os votos na ordem do ranking.

Semantica preservada em relacao a votacao sequencial:
- ordem do ranking preservada no resultado;
- par ocupado (contrato aberto) e pulado, nunca votado;
- par repetido na fila entra uma vez so por borda;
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

from engine.application.coleta_paralela_borda import coletar_top_n


async def votar_top_n(simbolos, votar, *, ocupados=(),
                      max_concorrencia=3, limite=None, timeout_s=None,
                      deadline_mono=None, rate_intervalo_s=0.0,
                      profiler=None, etapa=None, clock=None,
                      sleep=None, ao_concluir=None,
                      orcamento_minimo_item_s=0.0):
    """Vota `votar(symbol)` em paralelo para os top-N de `simbolos`.

    Retorna dict {symbol: (status, valor)} na ordem do ranking, com
    status 'ok' | 'timeout' | 'erro'. `limite` corta a fila apos N
    pares elegiveis (cap de votacoes da borda); None = fila inteira,
    sem teto global de posicoes. `max_concorrencia` limita quantas
    votacoes rodam ao mesmo tempo; nao e teto de posicoes abertas.
    Bug 25: ONDA UNICA com deadline GLOBAL (`deadline_mono` e/ou
    `timeout_s` como teto da onda inteira, nao por par nem por onda
    em serie): no estouro os pendentes sao cancelados/abandonados e
    a decisao sai com quem fechou, na ordem do ranking.
    `rate_intervalo_s` espaca os arranques (rate de LLM/rede).
    Cancelamento externo propaga para todas as votacoes em voo.
    """
    deadline = deadline_mono
    if timeout_s is not None:
        _agora = clock() if clock is not None else (
            __import__('asyncio').get_running_loop().time())
        teto = _agora + float(timeout_s)
        deadline = teto if deadline is None else min(deadline, teto)
    return await coletar_top_n(
        simbolos, votar, ocupados=ocupados,
        max_concorrencia=max_concorrencia, limite=limite,
        deadline_mono=deadline, rate_intervalo_s=rate_intervalo_s,
        profiler=profiler, etapa=etapa, clock=clock, sleep=sleep,
        ao_concluir=ao_concluir,
        orcamento_minimo_item_s=orcamento_minimo_item_s)
