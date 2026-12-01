"""Backoff exponencial com jitter para fontes que respondem 429 (GDELT).

Estado por fonte em <pasta>/gdelt-limite.json: n (429 seguidos), ate (epoch
do proximo pedido permitido). 1 pedido por janela: enquanto agora < ate nao
ha pedido. O ultimo dado bom fica no cache (a tabela da fonte nao e tocada).
Sem 429 nada e escrito: o estado so existe depois do primeiro 429."""
import json
import os
import random
from pathlib import Path

BASE_S = 900.0        # 1o 429: ~15 min
TETO_S = 6 * 3600.0   # nunca mais de ~6 h de espera
_ARQ = 'gdelt-limite.json'
FALHAS = {'marca_ok': 0}   # contador: falha de escrita nunca some em silencio


def intervalo_s(n, *, base=BASE_S, teto=TETO_S, rnd=random.random):
    """Espera apos o n-esimo 429 seguido: base*2**(n-1), com teto, jitter -25%..+25%."""
    n = max(1, int(n))
    bruto = min(float(teto), float(base) * (2 ** min(n - 1, 20)))
    return bruto * (0.75 + 0.5 * rnd())


def _le(pasta):
    try:
        d = json.loads((Path(pasta) / _ARQ).read_text(encoding='utf-8'))
        return d if type(d) is dict else {}
    except Exception:
        return {}


def _grava(pasta, d):
    p = Path(pasta) / _ARQ
    tmp = Path(str(p) + '.tmp')
    tmp.write_text(json.dumps(d, allow_nan=False, sort_keys=True), encoding='utf-8')
    os.replace(tmp, p)


def espera_restante_s(pasta, fonte, agora):
    """Segundos ate poder pedir de novo (0 = livre)."""
    e = _le(pasta).get(fonte)
    ate = e.get('ate') if type(e) is dict else None
    if type(ate) not in (int, float):
        return 0.0
    return max(0.0, float(ate) - float(agora))


def marca_429(pasta, fonte, agora, *, rnd=random.random):
    """Registra um 429; devolve {'n','ate','espera_s'}. Nunca levanta."""
    try:
        d = _le(pasta)
        e = d.get(fonte) if type(d.get(fonte)) is dict else {}
        n = int(e.get('n', 0) or 0) + 1
        esp = intervalo_s(n, rnd=rnd)
        d[fonte] = {'n': n, 'ate': float(agora) + esp}
        _grava(pasta, d)
        return {'n': n, 'ate': d[fonte]['ate'], 'espera_s': esp}
    except Exception:
        return {'n': 0, 'ate': float(agora) + BASE_S, 'espera_s': BASE_S}


def marca_ok(pasta, fonte):
    """Zera o contador da fonte (so escreve se havia estado)."""
    try:
        d = _le(pasta)
        if fonte in d:
            del d[fonte]
            _grava(pasta, d)
    except Exception:
        FALHAS['marca_ok'] += 1
