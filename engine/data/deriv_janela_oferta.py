"""Janela diaria de oferta Deriv (hotfix 5, v22x38; Driver 16:31 PROVADO
no cycle-log do incidente registrado):

    "Trading on forex contracts with duration less than 5 hours is not
    available from 21:00:00 to 23:59:59" (horario do servidor = UTC).

Todo contrato forex com duracao < 5h (o Omni opera 900s) esta BLOQUEADO
das 21:00:00 as 23:59:59 UTC, todo dia (= 18:00-20:59 BRT). Regra
derivada da mensagem da corretora - deterministica, sem chamada extra.
Pura, sem IO.
"""

_JANELA_INI_S = 21 * 3600          # 21:00:00 UTC (inclusive)
_JANELA_FIM_S = 24 * 3600          # 24:00:00 UTC (exclusive)


def forex_duracao_curta_bloqueada(epoch_s):
    """True = o BUY de um contrato forex <5h NESSE instante seria
    recusado pela janela diaria da Deriv. epoch_s numerico finito;
    fora disso = ValueError (fail-closed: nunca assume oferta)."""
    if (type(epoch_s) not in (int, float)
            or isinstance(epoch_s, bool) or epoch_s != epoch_s
            or epoch_s in (float('inf'), float('-inf'))):
        raise ValueError('epoch_invalido')
    tod = int(epoch_s) % 86400
    return _JANELA_INI_S <= tod < _JANELA_FIM_S
