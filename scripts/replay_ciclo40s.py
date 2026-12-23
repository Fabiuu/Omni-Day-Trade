"""Replay de timing do ciclo 40s a partir do cycle-log REAL.

Somente leitura. Entrada: cycle-log.jsonl de um dry/DEMO (linhas com
timing_etapas_s e/ou coleta_span_s e llm_routes). Saida: JSON com
n, p50, p95, max e ciclos acima de 40s (coleta e ciclo total), mais
latencia p50/p95/max por provedor/modelo. Nunca imprime prompt,
chave nem texto livre; so agregados numericos e nomes de rota.

Uso pre-instalador:
  python scripts/replay_ciclo40s.py cycle-log.jsonl [--limite-s 40]

rc 0 = p95 do ciclo <= limite e nenhum ciclo acima do limite;
rc 3 = estourou (nao instalar); rc 2 = sem dado real mensuravel
(n=0: replay nao prova nada, nunca inventa numero).
"""
import json
import sys
from collections import defaultdict

LIMITE_PADRAO_S = 40.0


def _pct(vals, p):
    if not vals:
        return None
    v = sorted(vals)
    return v[min(len(v) - 1, int(round(p * (len(v) - 1))))]


def _num(v):
    if type(v) in (int, float) and not isinstance(v, bool):
        f = float(v)
        if f == f and f not in (float('inf'), float('-inf')) and f >= 0:
            return f
    return None


def _stats(vals, limite):
    return dict(
        n=len(vals),
        p50_s=_pct(vals, 0.5),
        p95_s=_pct(vals, 0.95),
        max_s=max(vals) if vals else None,
        acima_limite=sum(1 for v in vals if v > limite),
    )


def resumo(linhas, limite_s=LIMITE_PADRAO_S):
    coleta, ciclo = [], []
    rotas = defaultdict(list)
    for lin in linhas:
        if not isinstance(lin, dict):
            continue
        etapas = lin.get('timing_etapas_s')
        if isinstance(etapas, dict):
            v = _num(etapas.get('coleta_s'))
            if v is not None:
                coleta.append(v)
            v = _num(etapas.get('ciclo_total_s'))
            if v is not None:
                ciclo.append(v)
        if not isinstance(etapas, dict) or 'coleta_s' not in etapas:
            v = _num(lin.get('coleta_span_s'))
            if v is not None:
                coleta.append(v)
        for r in (lin.get('llm_routes') or []):
            if not isinstance(r, dict):
                continue
            lat = _num(r.get('latency_s'))
            if lat is not None:
                rotas[str(r.get('provider')) + '/'
                      + str(r.get('model'))].append(lat)
    # Ciclo total e a metrica do deadline; sem ele, coleta e o piso
    # mensuravel (declarado em 'metrica', nunca disfarcado de ciclo).
    metrica = 'ciclo_total_s' if ciclo else 'coleta_s'
    principal = ciclo or coleta
    out = dict(
        limite_s=limite_s,
        metrica=metrica,
        ciclo=_stats(principal, limite_s),
        coleta=_stats(coleta, limite_s),
        rotas={k: _stats(v, limite_s)
               for k, v in sorted(rotas.items())},
    )
    p95 = out['ciclo']['p95_s']
    out['aprovado'] = bool(principal) and p95 is not None \
        and p95 <= limite_s and out['ciclo']['acima_limite'] == 0
    return out


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    limite = LIMITE_PADRAO_S
    if '--limite-s' in argv:
        i = argv.index('--limite-s')
        try:
            limite = float(argv[i + 1])
        except (IndexError, ValueError):
            print('erro: --limite-s invalido', file=sys.stderr)
            return 2
        del argv[i:i + 2]
    if len(argv) != 1 or limite <= 0:
        print('uso: replay_ciclo40s.py cycle-log.jsonl '
              '[--limite-s 40]', file=sys.stderr)
        return 2
    linhas = []
    try:
        with open(argv[0], encoding='utf-8') as fh:
            for raw in fh:
                try:
                    linhas.append(json.loads(raw))
                except ValueError:
                    continue
    except OSError as exc:
        print('erro: nao leu o cycle-log (%s)'
              % type(exc).__name__, file=sys.stderr)
        return 2
    out = resumo(linhas, limite)
    print(json.dumps(out, sort_keys=True, indent=1))
    if out['ciclo']['n'] == 0:
        return 2
    return 0 if out['aprovado'] else 3


if __name__ == '__main__':
    raise SystemExit(main())
