"""Par×hora em sombra no ciclo (ligacao 3B, item 3 rev4 + regra 20):
a cada borda, avalia o historico liquidado, funde o estado TIGHTEN-ONLY
persistido (sombra_estado) e MARCA os candidatos que o bloqueio pegaria
- em sombra NADA e recusado nem travado: a marca segue no registro do
ciclo para a prova de 100 ops comparaveis +2pp antes de qualquer
promocao a DEMO (e REAL nunca vira oficial sozinho).

IO limitado ao store atomico de sombra_estado; avaliacao e fusao sao
puras (par_hora_bloqueio). Fail-closed: store corrompido carrega
estado vazio (nada marcado) e o ciclo segue.
"""
from engine.data.par_hora_bloqueio import avalia, bloqueado
from engine.data.sombra_estado import carregar, fundir_par_hora

FUSO_BRT_S = -3 * 3600


def _hora_brt(ts):
    return int(((ts + FUSO_BRT_S) % 86400) // 3600)


def atualizar_sombra(work_root, ops, *, agora, payout=None):
    """Avalia `ops` (historico liquidado) e persiste a fusao
    tighten-only. Retorna {'avaliacao': ..., 'estado': ...}."""
    if type(agora) not in (int, float) or isinstance(agora, bool) or agora <= 0:
        raise ValueError('agora_invalido')
    av = avalia(ops, payout)
    estado = fundir_par_hora(work_root, av['sugeridos'], agora=agora)
    return {'avaliacao': av, 'estado': estado}


def marcar_candidatos(candidatos, estado, *, agora):
    """Marca copias dos candidatos com 'par_hora_sombra': True quando o
    estado persistido bloquearia (par, hora BRT de agora). NUNCA
    remove nem recusa. Retorna lista nova na mesma ordem."""
    if type(estado) is not dict:
        raise ValueError('estado_invalido')
    if type(agora) not in (int, float) or isinstance(agora, bool) or agora <= 0:
        raise ValueError('agora_invalido')
    hora = _hora_brt(agora)
    out = []
    for c in (candidatos if type(candidatos) is list else []):
        if type(c) is not dict or type(c.get('symbol')) is not str:
            raise ValueError('candidato_invalido')
        marcado = dict(c)
        if bloqueado(estado, c['symbol'], hora):
            marcado['par_hora_sombra'] = True
        out.append(marcado)
    return out


def ciclo(work_root, ops, candidatos, *, agora, payout=None):
    """Atalho do ciclo: atualiza a sombra e devolve candidatos
    marcados + avaliacao + estado, em uma passada."""
    att = atualizar_sombra(work_root, ops, agora=agora, payout=payout)
    marcados = marcar_candidatos(candidatos, att['estado'], agora=agora)
    return {'candidatos': marcados, 'avaliacao': att['avaliacao'],
            'estado': att['estado']}
