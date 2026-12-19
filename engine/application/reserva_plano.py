"""Reservas do plano por borda (ligacao 3B): converte a saida de
engine.data.plano_borda.plano_borda() em pedidos de reserva ORDENADOS,
um por contrato aprovado, com vinculo cycle_id+symbol (design aprovado
15:22/15:23).

Pura, sem IO. NAO reserva nada: devolve as especificacoes para o
dispatch executar UMA A UMA, na ordem, cada uma pelo MESMO caminho
atomico de hoje (decision -> intent -> buy numa tx), re-lendo o gate
pre-dispatch (hotfix 4) IMEDIATAMENTE ANTES DE CADA CONTRATO - um
PAUSAR/PARAR entre a 1a e a 2a compra barra SOMENTE as seguintes,
nunca a ja comprada. Sombra (regra 20) NUNCA gera pedido de reserva:
vai para 'sombras' so para registro no ciclo.
"""
import re

_CYCLE_RE = re.compile(r'[A-Za-z0-9_.:-]{1,64}')


def reservas_do_plano(planos, *, cycle_id):
    """Retorna {'reservas': [...], 'sombras': [...]}.
    reservas: [{'symbol','direction','stake','proposal_id','motivos'}]
    na ordem de prioridade do plano; proposal_id = '<cycle_id>:<symbol>'.
    sombras: mesmas chaves sem proposal_id, so para registro."""
    if type(cycle_id) is not str or _CYCLE_RE.fullmatch(cycle_id) is None:
        raise ValueError('cycle_id_invalido')
    reservas = []
    sombras = []
    # Empilhar: 2+ planos do mesmo par na MESMA direcao geram 2+
    # reservas (sem teto por par); direcao oposta no mesmo par na
    # mesma borda segue fail-closed. proposal_id ganha sufixo de
    # ocorrencia a partir da 2a reserva do par para seguir unico.
    direcoes_vistas = {}
    ocorrencias = {}
    for p in planos:
        symbol = p['symbol']
        if type(symbol) is not str or not symbol:
            raise ValueError('symbol_invalido')
        if p.get('direction') not in ('CALL', 'PUT'):
            raise ValueError('direction_invalida')
        vista = direcoes_vistas.setdefault(symbol, p['direction'])
        if vista != p['direction']:
            raise ValueError('par_duplicado_na_borda')
        if p.get('sombra') is True or not p.get('stake'):
            sombras.append({'symbol': symbol,
                            'direction': p['direction'],
                            'motivos': list(p.get('motivos') or []),
                            'confianca': p.get('confianca'),
                            'confianca_rotulo': p.get('confianca_rotulo')})
            continue
        stake = p['stake']
        if type(stake) not in (int, float) or not stake > 0:
            raise ValueError('stake_invalido')
        ocorrencias[symbol] = ocorrencias.get(symbol, 0) + 1
        sufixo = ('' if ocorrencias[symbol] == 1
                  else ':%d' % ocorrencias[symbol])
        reservas.append({'symbol': symbol,
                         'direction': p['direction'],
                         'stake': float(stake),
                         'proposal_id': '%s:%s%s' % (cycle_id, symbol,
                                                     sufixo),
                         'motivos': list(p.get('motivos') or [])})
    return {'reservas': reservas, 'sombras': sombras}
