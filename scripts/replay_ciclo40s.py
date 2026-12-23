"""Replay de timing do pipeline historico contra o deadline de 40s.

Somente leitura. Entrada: um ou mais cycle-log.jsonl reais de
dry/DEMO (linhas com timing_etapas_s, profiling_etapas,
coleta_span_s e llm_routes). Saida: JSON com n/p50/p95/max e ciclos
acima de 40s (coleta, ciclo total e CADA etapa do pipeline: prep,
candle, especialistas, sintese, favor_contra, agentes, decisao,
reserva, onda, pre_coleta), mais latencia por provedor/modelo e a
etapa que mais estoura. Meta: ZERO ciclos acima de 40s. Nunca
imprime prompt, chave nem texto livre; so agregados numericos e
nomes de etapa/rota.

Uso pre-instalador:
  python scripts/replay_ciclo40s.py cycle-log.jsonl [...] [--limite-s 40]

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
    por_etapa = defaultdict(list)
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
            for nome, valor in etapas.items():
                v = _num(valor)
                if v is not None and type(nome) is str:
                    por_etapa[nome].append(v)
        prof = lin.get('profiling_etapas')
        if isinstance(prof, dict):
            # Snapshot do ProfilerEtapas (onda/pre-coleta) e o
            # profiling por par: etapas com duracao_s medida.
            for nome, info in (prof.get('etapas') or {}).items():
                if type(nome) is not str or not isinstance(info, dict):
                    continue
                v = _num(info.get('duracao_s'))
                if v is not None:
                    por_etapa[nome + '_s'].append(v)
            v = _num(prof.get('decorrido_s'))
            if v is not None:
                por_etapa['profiling_decorrido_s'].append(v)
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
        etapas={k: _stats(v, limite_s)
                for k, v in sorted(por_etapa.items())},
    )
    # Etapa gargalo: maior p95 entre as etapas do pipeline (fora a
    # metrica principal), para atacar a causa e nao o sintoma.
    cand = [(v['p95_s'], k) for k, v in out['etapas'].items()
            if v['p95_s'] is not None
            and k not in ('ciclo_total_s', 'coleta_s')]
    out['etapa_gargalo'] = (max(cand)[1] if cand else None)
    out['meta_zero_acima'] = out['ciclo']['acima_limite'] == 0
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
    if not argv or limite <= 0:
        print('uso: replay_ciclo40s.py cycle-log.jsonl [...] '
              '[--limite-s 40]', file=sys.stderr)
        return 2
    linhas = []
    for caminho in argv:
        try:
            with open(caminho, encoding='utf-8') as fh:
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
