"""Conta o top-N em sombra a partir de cycle-logs (offline, so contagens).

Le linhas JSON com rank_borda / top2_teria_cortado (marca de
ODT_LLM_TOP_N_SOMBRA) e devolve contagens por posicao: linhas, candidatos
com votos e entradas aprovadas; mais quantas aprovadas teriam sido
cortadas pelo top-N. Nao imprime simbolo, id, chave nem texto livre.
Uso: python scripts/conta_top_n.py <cycle-log.jsonl> [...]
Contrafactual, amostra pequena: nao prova estatistica."""
from __future__ import annotations

import json
import sys
from pathlib import Path


def conta(linhas):
    por = {}
    n_sombra = None
    aprov_vistas = set()
    cortadas_aprov = 0
    aprov_total = 0
    for raw in linhas:
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if type(d) is not dict:
            continue
        r = d.get('rank_borda')
        if type(r) is not int or isinstance(r, bool) or r < 1:
            continue
        if type(d.get('top_n_sombra')) is int:
            n_sombra = d['top_n_sombra']
        b = por.setdefault(r, dict(linhas=0, com_votos=0, aprovadas=0))
        b['linhas'] += 1
        if type(d.get('votes')) is dict:
            b['com_votos'] += 1
        if d.get('approved') is True:
            chave = (r, d.get('symbol'), d.get('candle_ancora_utc'),
                     d.get('ts_epoch'))
            if chave in aprov_vistas:
                continue
            aprov_vistas.add(chave)
            b['aprovadas'] += 1
            aprov_total += 1
            if d.get('top2_teria_cortado') is True:
                cortadas_aprov += 1
    return dict(
        top_n_sombra=n_sombra,
        por_rank={str(k): por[k] for k in sorted(por)},
        aprovadas_total=aprov_total,
        aprovadas_que_o_top_n_teria_cortado=cortadas_aprov)


def main(argv=None):
    arq = list(sys.argv[1:] if argv is None else argv)
    linhas = []
    for a in arq:
        linhas += Path(a).read_text(encoding='utf-8').splitlines()
    print(json.dumps(conta(linhas), indent=1, sort_keys=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())
