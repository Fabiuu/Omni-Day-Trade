"""Estado explicito warming_up (n/50) por par, so LOG (atras de
ODT_WARMING_UP_ESTADO). Informativo: nao muda voto, reason_code, quorum nem
ordem. Conta as velas M1 fechadas do feed (mesma fonte de _feed_contexts) e
devolve {simbolo: 'n/50'} enquanto n < 50; vazio quando o par ja tem 50.
Erro vira contador, nunca excecao.
"""
FLAG = 'ODT_WARMING_UP_ESTADO'
MINIMO = 50
FALHAS = 0


def n_fechadas(feed, agora, mono):
    global FALHAS
    try:
        view = feed.snapshot(agora, mono)
        batch = view.get('candle_batch') if type(view) is dict else None
        return len(list(batch.closed)) if batch else 0
    except (AttributeError, TypeError, ValueError, KeyError):
        FALHAS += 1
        return None


def estado(feed, simbolo, agora, mono):
    n = n_fechadas(feed, agora, mono)
    if n is None or n >= MINIMO:
        return {}
    return {str(simbolo): '%d/%d' % (n, MINIMO)}
