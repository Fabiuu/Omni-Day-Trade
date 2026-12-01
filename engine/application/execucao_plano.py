"""Execucao ordenada das reservas do plano (ligacao 3B): aplica os
pedidos UM A UM, na ordem de prioridade, re-lendo o gate pre-dispatch
(hotfix 4) IMEDIATAMENTE ANTES DE CADA CONTRATO.

Invariante pinada (design aprovado 15:22/15:23): um PAUSAR/PARAR que
apareca ENTRE a 1a e a 2a compra barra SOMENTE as compras seguintes -
a ja executada NUNCA e desfeita por este loop (cada compra e uma tx
atomica propria, mesmo caminho de hoje).

Pura, sem IO: o gate e o aplicador sao injetados. Na ligacao real o
aplicador executa decision -> intent -> buy numa unica tx (executor
de hoje) e o gate re-le o estado de controle; aqui o loop garante a
ordem, a parada e o motivo auditavel por contrato.
"""


def executar_reservas(reservas, *, gate, aplicar):
    """Percorre `reservas` na ordem. Antes de cada uma chama gate():
    retorno None = segue; qualquer outro valor = motivo do bloqueio,
    para o loop e marca ESSA e TODAS as seguintes como bloqueadas com
    esse motivo. aplicar(reserva) executa UMA reserva (deve ser
    atomica). Retorna {'executadas': [...], 'bloqueadas':
    [{'reserva', 'motivo'}], 'gate_chamadas': N}. Se aplicar() lanca,
    o loop para e a excecao sobe - as anteriores ja estao commitadas
    pela propria tx do aplicador."""
    if not callable(gate) or not callable(aplicar):
        raise ValueError('gate_e_aplicar_obrigatorios')
    executadas = []
    bloqueadas = []
    chamadas = 0
    for i, r in enumerate(reservas):
        chamadas += 1
        motivo = gate()
        if motivo is not None:
            for resto in reservas[i:]:
                bloqueadas.append({'reserva': resto, 'motivo': motivo})
            break
        aplicar(r)
        executadas.append(r)
    return {'executadas': executadas, 'bloqueadas': bloqueadas,
            'gate_chamadas': chamadas}


async def executar_reservas_async(reservas, *, gate, aplicar):
    """Variante async de executar_reservas (ligacao 3B no runner): a
    MESMA invariante - gate re-lido IMEDIATAMENTE ANTES DE CADA
    CONTRATO (PAUSAR/limite diario que apareca entre a 1a e a 2a
    compra barra SOMENTE as seguintes; a ja executada nunca e
    desfeita por este loop) - com o aplicador aguardado (await) por
    contrato, na ordem, um de cada vez. motivo de gate != None para
    o loop e marca essa e todas as seguintes como bloqueadas com o
    mesmo motivo; excecao do aplicador sobe com as anteriores ja
    commitadas pela propria tx. Retorna {'executadas','bloqueadas',
    'gate_chamadas'}."""
    if not callable(gate) or not callable(aplicar):
        raise ValueError('gate_e_aplicar_obrigatorios')
    executadas = []
    bloqueadas = []
    chamadas = 0
    for i, r in enumerate(reservas):
        chamadas += 1
        motivo = gate()
        if motivo is not None:
            for resto in reservas[i:]:
                bloqueadas.append({'reserva': resto, 'motivo': motivo})
            break
        await aplicar(r)
        executadas.append(r)
    return {'executadas': executadas, 'bloqueadas': bloqueadas,
            'gate_chamadas': chamadas}
