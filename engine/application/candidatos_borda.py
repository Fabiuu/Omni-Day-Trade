"""Candidatos da borda (ligacao 3B): converte as selecoes por par do
runner (simbolo, direcao, confianca bruta) na entrada do orquestrador
multi-par, aplicando a calibracao isotonica quando ha mapa
(item 12: >=100 ops liquidadas; abaixo disso a confianca segue BRUTA
e o plano rotula "nao calibrada").

Pura, sem IO. NENHUMA decisao nova aqui: quem filtra e o
plano_borda (teto/perna/universo dos 25). Entrada forcada NUNCA chega
como candidato de dinheiro: marcada forcada=True (a cadeia a manda
para sombra, regra rev4).
"""
from engine.data.confidence_calibration import aplica


def montar_candidatos(selecoes, *, mapa=None):
    """selecoes: [{'symbol','direction','confianca','forcada'?}] com
    direction CALL/PUT e confianca em [0,1]. Retorna
    {'candidatos': [...], 'calibrada': bool}. Fail-closed: selecao
    invalida levanta ValueError; mapa None => calibrada False."""
    if type(selecoes) is not list:
        raise ValueError('selecoes_invalidas')
    if mapa is not None and type(mapa) is not list:
        raise ValueError('mapa_invalido')
    calibrada = mapa is not None
    out = []
    for s in selecoes:
        if (type(s) is not dict or type(s.get('symbol')) is not str
                or not s['symbol'] or s.get('direction') not in ('CALL', 'PUT')):
            raise ValueError('selecao_invalida')
        conf = s.get('confianca')
        if (type(conf) not in (int, float) or isinstance(conf, bool)
                or not 0.0 <= conf <= 1.0):
            raise ValueError('confianca_invalida')
        c = {'symbol': s['symbol'], 'direction': s['direction'],
             'confianca': aplica(mapa, conf) if calibrada else conf}
        if s.get('forcada') is True:
            c['forcada'] = True
        out.append(c)
    return {'candidatos': out, 'calibrada': calibrada}
