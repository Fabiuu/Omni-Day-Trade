"""Candle de 1 min montado dos ticks, em MODO SOMBRA (assistente 30/11).

So grava local vs API para medir o lag; NUNCA decide, nunca altera ancora,
gate ou voto. Funcoes puras sobre a lista de ticks (epoch, quote) do feed.
"""

FALHAS = {'entrada_invalida': 0}


def _num(v):
    return type(v) in (int, float) and not isinstance(v, bool)


def candle_local(ticks, abertura_epoch, periodo_s=60):
    """OHLC dos ticks com abertura <= epoch < abertura+periodo_s.
    Retorna dict ou None (sem ticks no minuto). 'pronto_epoch' e o epoch do
    primeiro tick >= fechamento (None se o minuto ainda nao virou)."""
    if not _num(abertura_epoch):
        FALHAS['entrada_invalida'] += 1
        return None
    fecha = abertura_epoch + periodo_s
    dentro = []
    pronto = None
    for t in list(ticks or ()):
        if type(t) not in (tuple, list) or len(t) < 2 \
                or not _num(t[0]) or not _num(t[1]):
            FALHAS['entrada_invalida'] += 1
            continue
        if abertura_epoch <= t[0] < fecha:
            dentro.append((t[0], t[1]))
        elif t[0] >= fecha and pronto is None:
            pronto = t[0]
    if not dentro:
        return None
    dentro.sort(key=lambda x: x[0])
    q = [x[1] for x in dentro]
    return dict(open=q[0], high=max(q), low=min(q), close=q[-1],
                n_ticks=len(q), abertura=abertura_epoch, pronto_epoch=pronto)


def compara(local, api):
    """api: objeto com epoch/open/high/low/close (Candle da API) ou None.
    Retorna dict com diferencas (local - api) ou motivo."""
    if local is None:
        return dict(status='sem_local')
    if api is None:
        return dict(status='sem_api')
    out = dict(status='ok')
    for k in ('open', 'high', 'low', 'close'):
        a = getattr(api, k, None)
        out['d_' + k] = (round(float(local[k]) - float(a), 8)
                         if _num(a) else None)
    return out
