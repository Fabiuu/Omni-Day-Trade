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

from engine.application.ciclo_deadline import onda_unica

# Concorrencia da borda multi-par: teto de SIMULTANEIDADE (coleta e
# votacao), nunca teto de posicoes/pares. Com a pre-coleta limitada a
# 3 pares, a onda de votacao parava no 3o par e o resto da fila caia
# na coleta+voto sequencial (20-32s/par), estourando o teto da borda
# com 3-5 de 25 pares votando. No multi a pre-coleta cobre o universo
# inteiro da fila e a onda vota em paralelo com esta concorrencia;
# quorum/confianca/gates de entrada intactos a jusante.
CONCORRENCIA_COLETA_BORDA = 8
# Bug 25: onda UNICA de votacao (fila inteira de uma vez, sem ondas
# em serie somando tetos); o deadline global cancela a cauda e a
# decisao sai com os pares do topo do ranking que fecharam.
# Bug 29 (borda-40): janela abre em E-40 e ranking+pre-coleta+onda
# cabem em 28s (reserva 12s consumo+dispatch, meta janela->dispatch
# <=40s). Onda dos 25 com a concorrencia provada de 6 e rate curto,
# salvando/consumindo votos conforme chegam (corte nao descarta quem
# fechou); pre-coleta dos 25 na concorrencia provada de 8 (25 de uma
# vez inflaciona relogio injetado e provedores). Concorrencia e teto de
# simultaneidade/rate, nunca de posicoes.
CONCORRENCIA_VOTACAO_BORDA = 6
RATE_ARRANQUE_COLETA_S = 0.15
RATE_ARRANQUE_VOTACAO_S = 0.1
# Orcamento minimo pra um par arrancar a votacao: sem esse restante
# ate o deadline ele nao fecha especialistas e so consome LLM/429.
ORCAMENTO_MINIMO_VOTACAO_S = 6.0
PRE_COLETA_LEGADO = 3


def limite_pre_coleta(multi_par_ativo, tamanho_fila):
    """Quantos pares da fila entram na pre-coleta paralela da borda.

    Multi-par ligado = fila inteira (universo); desligado = legado 3
    (rollback serial byte-identico)."""
    if multi_par_ativo:
        return max(0, int(tamanho_fila))
    return min(PRE_COLETA_LEGADO, max(0, int(tamanho_fila)))


async def coletar_top_n(simbolos, coletar, *, ocupados=(),
                        max_concorrencia=4, limite=None,
                        deadline_mono=None, rate_intervalo_s=0.0,
                        profiler=None, etapa=None, clock=None,
                        sleep=None, ao_concluir=None,
                        orcamento_minimo_item_s=0.0):
    """Coleta `coletar(symbol)` em ONDA UNICA paralela para os top-N.

    Retorna dict {symbol: (status, valor)} na ordem do ranking, com
    status 'ok' | 'timeout' | 'erro'. `limite` corta a fila apos N
    pares elegiveis (cap de coletas da borda); None = fila inteira.
    `max_concorrencia` + `rate_intervalo_s` limitam simultaneidade e
    ritmo de arranque; nao sao teto de posicoes abertas.
    `deadline_mono` e o teto GLOBAL da onda: no estouro os pendentes
    sao cancelados/abandonados (timeout) e o resultado sai com quem
    fechou - nunca uma segunda onda com teto novo.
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
    return await onda_unica(
        fila, coletar, concorrencia=max(1, int(max_concorrencia)),
        rate_intervalo_s=rate_intervalo_s, deadline_mono=deadline_mono,
        profiler=profiler, etapa=etapa, clock=clock, sleep=sleep,
        ao_concluir=ao_concluir,
        orcamento_minimo_item_s=orcamento_minimo_item_s)
