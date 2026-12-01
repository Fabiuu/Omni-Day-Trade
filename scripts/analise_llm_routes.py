"""v22x37h: resumo de timing da IA real a partir do cycle-log de um dry.

Somente leitura. Entrada: cycle-log.jsonl (campo llm_routes por linha).
Saida: JSON com contagem, ok, 429, timeouts e p50/p95 de latencia por
provedor/modelo. Nunca imprime prompt, chave nem texto livre."""
import json
import sys
from collections import defaultdict


def _pct(vals, p):
    if not vals:
        return None
    v = sorted(vals)
    return v[min(len(v) - 1, int(round(p * (len(v) - 1))))]


def resumo(linhas):
    grupos = defaultdict(lambda: dict(n=0, ok=0, http_429=0, outros_erros=0,
                                      lat=[]))
    for lin in linhas:
        for r in (lin.get('llm_routes') or []):
            if not isinstance(r, dict):
                continue
            g = grupos[(str(r.get('provider')), str(r.get('model')))]
            g['n'] += 1
            lat = r.get('latency_s')
            if type(lat) in (int, float) and not isinstance(lat, bool):
                g['lat'].append(float(lat))
            if r.get('outcome') == 'ok':
                g['ok'] += 1
            elif r.get('status') == 429:
                g['http_429'] += 1
            else:
                g['outros_erros'] += 1
    out = {}
    for (prov, mod), g in sorted(grupos.items()):
        out[prov + '/' + mod] = dict(
            n=g['n'], ok=g['ok'], http_429=g['http_429'],
            outros_erros=g['outros_erros'],
            lat_p50_s=_pct(g['lat'], 0.5), lat_p95_s=_pct(g['lat'], 0.95),
            lat_max_s=max(g['lat']) if g['lat'] else None)
    return out


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    linhas = []
    with open(argv[0], encoding='utf-8') as fh:
        for raw in fh:
            try:
                linhas.append(json.loads(raw))
            except ValueError:
                continue
    print(json.dumps(resumo(linhas), sort_keys=True, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
