"""Relatorio pos-DRY em markdown curto, a partir do cycle-log (pacote 6).

SOMENTE LEITURA: abre o cycle-log em 'r', nunca escreve nele, nem no ledger;
sem rede, sem chave, sem import do motor. Nao imprime prompt, chave nem texto
livre: so nomes de agente/rota, codigos de motivo saneados e numeros.

Secoes: (1) votos por agente (validos / missing / invalidos / abstencao e o
motivo mais comum); (2) rota e modelo por agente com latencia p50/p95 e
finish; (3) contagem de 429 e cooldown; (4) duracao do ciclo (p50/p95/max)
contra o prazo do ciclo, com alerta se p95 > 80% do prazo. O rodape lista os campos que NAO
existem no cycle-log e marca como HIPOTESE o que e inferencia.

Uso: python scripts/relatorio_pos_dry.py --cycle-log <cycle-log.jsonl>
         [--cycle-log <outro.jsonl> ...] [--saida <relatorio.md>]
Sem --saida imprime no stdout. --saida so aceita nome .md e recusa
sobrescrever uma das entradas."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

# Prazo do ciclo: NAO existe campo de prazo no cycle-log. Constantes do
# e2843b59 (scripts/aceite_1_live_demo.py desse commit), usadas como parametro
# fixo; cada uma com arquivo:linha no rodape do relatorio.
PRAZO_LLM_TOLERA_S = 12        # :2265 TOLERA_1_CANDLE_PRAZO_LLM_S (E-12)
CANDLE_PERIODO_S = 60          # :157
CANDLE_ROLL_MARGEM_S = 10.0    # :158 (prazo legado: virada + margem)
LIMIAR_ALERTA = 0.80           # pedido ddecisão registrada
_SEGURO = re.compile(r'[^A-Za-z0-9_.:/-]')


def _s(v, n=48):
    """Saneia um rotulo vindo do log: so [A-Za-z0-9_.:/-], tamanho limitado."""
    return _SEGURO.sub('_', str(v))[:n] if v is not None else '-'


def _num(v):
    return type(v) in (int, float) and not isinstance(v, bool)


def _pct(vals, p):
    if not vals:
        return None
    v = sorted(vals)
    return v[min(len(v) - 1, int(round(p * (len(v) - 1))))]


def le_linhas(caminhos):
    """Devolve (linhas, ilegiveis). Linha que nao e objeto JSON conta como
    ilegivel e e ignorada."""
    linhas, ruins = [], 0
    for c in caminhos:
        with open(c, 'r', encoding='utf-8') as fh:
            for raw in fh:
                if not raw.strip():
                    continue
                try:
                    d = json.loads(raw)
                except ValueError:
                    ruins += 1
                    continue
                if isinstance(d, dict):
                    linhas.append(d)
                else:
                    ruins += 1
    return linhas, ruins


def classe_voto(v):
    """valido | invalido | missing | abstencao (regra declarada: ver rodape)."""
    if not isinstance(v, dict):
        return 'missing'
    if v.get('status') == 'available':
        return 'valido'
    rc = str(v.get('reason_code') or '')
    if rc.startswith('invalid') or v.get('falha_clara') \
            or isinstance(v.get('invalid_provedor'), dict):
        return 'invalido'
    if rc in ('abstain', 'esperar'):
        return 'abstencao'
    return 'missing'


def _chaves(obj, achado):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if 'cooldown' in str(k).lower():
                achado.append(str(k))
            _chaves(v, achado)
    elif isinstance(obj, list):
        for v in obj:
            _chaves(v, achado)


def prazo_llm_abs(anchor, entry):
    """Instante absoluto (epoch) limite das LLMs da coleta, pelo e2843b59
    (_prazo_llm_s, tolerancia de 1 candle ligada): min(entry-12,
    anchor+2*60-1). Legado (sem tolerancia): anchor+60+10."""
    return min(entry - PRAZO_LLM_TOLERA_S, anchor + 2 * CANDLE_PERIODO_S - 1)


def _ids(cycle_id):
    """'SIMBOLO:anchor:entry' -> (anchor, entry) ou None."""
    if not isinstance(cycle_id, str):
        return None
    p = cycle_id.split(':')
    if len(p) != 3:
        return None
    try:
        return int(p[1]), int(p[2])
    except ValueError:
        return None


def analisa_duracao(linhas):
    """Duracao por ciclo contra o prazo. Por ciclo (cycle_id) uma amostra:
    coleta_s (>0) e ciclo_total_s (so existe na linha final da decisao).
    prazo_coleta = prazo_llm_abs - candle_ancora_utc (HIPOTESE: o inicio da
    coleta ~ candle_ancora_utc, prep < ~1 s); prazo_ciclo = prazo_llm_abs -
    (ts_epoch - ciclo_total_s) (HIPOTESE: ts_epoch e o fim da decisao, +-1 s)."""
    col, tot = {}, {}
    for d in linhas:
        t = d.get('timing_etapas_s')
        ids = _ids(d.get('cycle_id'))
        if not isinstance(t, dict) or ids is None:
            continue
        chave = (d.get('run_id'), d.get('cycle_id'))
        alvo = prazo_llm_abs(*ids)
        c = t.get('coleta_s')
        if _num(c) and c > 0 and chave not in col:
            ini = d.get('candle_ancora_utc')
            col[chave] = (float(c), (alvo - ini) if _num(ini) else None)
        ct = t.get('ciclo_total_s')
        if _num(ct) and ct > 0 and chave not in tot:
            fim = d.get('ts_epoch')
            tot[chave] = (float(ct),
                          (alvo - (fim - ct)) if _num(fim) else None)
    return dict(coleta=list(col.values()), total=list(tot.values()))


def analisa(linhas):
    # 1) votos: uma vez por (run, ciclo, conteudo): a mesma coleta reaparece
    # em varias linhas de gate (no_quorum + FALLBACK_FORCADO)
    vistos, ciclos = set(), 0
    por_ag = defaultdict(lambda: Counter())
    motivos = defaultdict(lambda: Counter())
    finish = defaultdict(lambda: Counter())
    rota_real = defaultdict(lambda: Counter())
    modelo_voto = defaultdict(lambda: Counter())
    for d in linhas:
        votes = d.get('votes')
        if not isinstance(votes, dict):
            continue
        h = hashlib.sha256(json.dumps(votes, sort_keys=True, default=str
                                      ).encode()).hexdigest()
        chave = (d.get('run_id'), d.get('cycle_id'), h)
        if chave in vistos:
            continue
        vistos.add(chave)
        ciclos += 1
        for ag, v in votes.items():
            c = classe_voto(v)
            por_ag[_s(ag)][c] += 1
            if c != 'valido' and isinstance(v, dict):
                motivos[_s(ag)][_s(v.get('reason_code'), 40)] += 1
            if isinstance(v, dict):
                ip = v.get('invalid_provedor')
                if isinstance(ip, dict) and ip.get('finish') is not None:
                    finish[_s(ag)][_s(ip.get('finish'), 24)] += 1
                if isinstance(v.get('rota_real'), str):
                    rota_real[_s(ag)][_s(v['rota_real'])] += 1
                if isinstance(v.get('model'), str):
                    modelo_voto[_s(ag)][_s(v['model'])] += 1
    # 2) rotas por agente
    rotas = defaultdict(lambda: dict(n=0, ok=0, h429=0, tmo=0, out=0, lat=[]))
    n_rotas = sem_agente = com_finish_rota = 0
    n429 = 0
    for d in linhas:
        for r in (d.get('llm_routes') or []):
            if not isinstance(r, dict):
                continue
            n_rotas += 1
            ag = r.get('agent')
            if not isinstance(ag, str) or not ag:
                sem_agente += 1
                ag = 'desconhecido'
            if r.get('finish') is not None:
                com_finish_rota += 1
            g = rotas[(_s(ag), _s(r.get('provider')), _s(r.get('model')))]
            g['n'] += 1
            if _num(r.get('latency_s')):
                g['lat'].append(float(r['latency_s']))
            err = str(r.get('error') or '')
            if r.get('outcome') == 'ok':
                g['ok'] += 1
            elif r.get('status') == 429:
                g['h429'] += 1
                n429 += 1
            elif 'timeout' in err.lower() or 'deadline' in err.lower():
                g['tmo'] += 1
            else:
                g['out'] += 1
    # 3) cooldown: so existe se algum campo com esse nome foi gravado
    achados = []
    for d in linhas:
        _chaves(d, achados)
    anel429 = 0
    for d in linhas:
        anel = d.get('llm_anel')
        if isinstance(anel, dict):
            for prov in anel.values():
                if isinstance(prov, dict):
                    for st in prov.values():
                        if isinstance(st, dict) and type(st.get('n429')) is int:
                            anel429 += st['n429']
    durs = analisa_duracao(linhas)
    return dict(duracao=durs, ciclos=ciclos, por_ag=por_ag, motivos=motivos, finish=finish,
                rota_real=rota_real, modelo_voto=modelo_voto, rotas=rotas,
                n_rotas=n_rotas, sem_agente=sem_agente,
                com_finish_rota=com_finish_rota, n429=n429, anel429=anel429,
                cooldown_chaves=sorted(set(achados)))


def _f(x):
    return '-' if x is None else ('%.3f' % x)


def _top(cnt):
    if not cnt:
        return '-'
    k, n = sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))[0]
    return '%s (%d)' % (k, n)


def _linha_dur(nome, pares):
    """pares: [(duracao_s, prazo_s|None)]. Devolve (linha, pct_p95|None)."""
    if not pares:
        return '| %s | 0 | n/d | n/d | n/d | n/d | n/d | n/d |' % nome, None
    d = [x[0] for x in pares]
    pcts = [x[0] / x[1] for x in pares if x[1] and x[1] > 0]
    pp = _pct(pcts, .95) if pcts else None
    pr = [x[1] for x in pares if x[1] and x[1] > 0]
    return ('| %s | %d | %s | %s | %s | %s | %s | %s |' % (
        nome, len(d), _f(_pct(d, .5)), _f(_pct(d, .95)), _f(max(d)),
        _f(_pct(pr, .5)) if pr else 'n/d',
        '%.0f%%' % (100 * pp) if pp is not None else 'n/d',
        '%.0f%%' % (100 * max(pcts)) if pcts else 'n/d'), pp)


def _render_duracao(dur):
    o = ['', '## 4. Duracao do ciclo contra o prazo', '',
         '| medida | n | p50 s | p95 s | max s | prazo p50 s | p95 do % do prazo | max % |',
         '|---|---|---|---|---|---|---|---|']
    l1, p1 = _linha_dur('coleta (LLMs) vs prazo LLM', dur['coleta'])
    l2, p2 = _linha_dur('ciclo_total_s vs prazo', dur['total'])
    o += [l1, l2, '']
    alerta = [n for n, p in (('coleta', p1), ('ciclo_total', p2))
              if p is not None and p > LIMIAR_ALERTA]
    if alerta:
        o.append('**ALERTA: p95 acima de 80%% do prazo em: %s. Primeiro ajuste '
                 'pos-DRY: ligar ODT_TIMEOUT_AGENTE.**' % ', '.join(alerta))
    elif p1 is None and p2 is None:
        o.append('Sem dados de duracao/prazo (n/d): nenhum alerta calculavel.')
    else:
        o.append('Sem alerta: p95 <= 80% do prazo.')
    return o


def renderiza(a, fontes, ilegiveis):
    o = ['# Relatorio pos-DRY (cycle-log)', '',
         'Fontes: %s | ciclos com votos: %d | linhas ilegiveis: %d' % (
             ', '.join(_s(Path(f).name, 80) for f in fontes), a['ciclos'],
             ilegiveis), '',
         '## 1. Votos por agente', '',
         '| agente | validos | missing | invalidos | abstencao | motivo mais comum (nao valido) |',
         '|---|---|---|---|---|---|']
    for ag in sorted(a['por_ag']):
        c = a['por_ag'][ag]
        o.append('| %s | %d | %d | %d | %d | %s |' % (
            ag, c['valido'], c['missing'], c['invalido'], c['abstencao'],
            _top(a['motivos'][ag])))
    o += ['', '## 2. Rota e modelo por agente', '',
          '| agente | provedor | modelo | n | ok | p50 s | p95 s | finish |',
          '|---|---|---|---|---|---|---|---|']
    for (ag, prov, mod), g in sorted(a['rotas'].items()):
        o.append('| %s | %s | %s | %d | %d | %s | %s | %s |' % (
            ag, prov, mod, g['n'], g['ok'], _f(_pct(g['lat'], .5)),
            _f(_pct(g['lat'], .95)),
            _top(a['finish'].get(ag)) if a['finish'].get(ag) else 'n/d'))
    if a['rota_real'] or a['modelo_voto']:
        o += ['', 'Rota real / modelo registrados no voto:']
        for ag in sorted(set(a['rota_real']) | set(a['modelo_voto'])):
            o.append('- %s: rota_real %s; modelo %s' % (
                ag, _top(a['rota_real'].get(ag)), _top(a['modelo_voto'].get(ag))))
    tot = Counter()
    for g in a['rotas'].values():
        tot['h429'] += g['h429']
        tot['tmo'] += g['tmo']
        tot['out'] += g['out']
    o += ['', '## 3. 429 e cooldown', '',
          '- chamadas LLM no log: %d | 429: %d | timeouts/deadline: %d | outros erros: %d' % (
              a['n_rotas'], tot['h429'], tot['tmo'], tot['out']),
          '- 429 pelo resumo llm_anel (n429, soma): %d' % a['anel429']]
    for (ag, prov, mod), g in sorted(a['rotas'].items()):
        if g['h429']:
            o.append('- 429 em %s / %s / %s: %d' % (ag, prov, mod, g['h429']))
    if a['cooldown_chaves']:
        o.append('- campos de cooldown no log: ' + ', '.join(
            _s(k) for k in a['cooldown_chaves']))
    else:
        o.append('- cooldown: NAO registrado no cycle-log (nenhum campo)')
    o += _render_duracao(a['duracao'])
    o += ['', '## Campos ausentes e hipoteses', '']
    if a['sem_agente']:
        o.append('- agente: ausente em %d de %d chamadas (aparece como '
                 '"desconhecido"). HIPOTESE: anel por agente desligado '
                 'nessas chamadas.' % (
                     a['sem_agente'], a['n_rotas']))
    if not a['com_finish_rota']:
        o.append('- finish: NAO existe em llm_routes. So aparece em '
                 'votes[agente].invalid_provedor.finish (votos invalidos); '
                 '"n/d" = sem registro, nao "stop".')
    if not a['cooldown_chaves']:
        o.append('- cooldown: o motor guarda o contador so em memoria; sem '
                 'campo no log, o numero de cooldowns nao pode ser lido aqui.')
    o += ['- prazo: NAO existe campo de prazo no cycle-log; calculado do cycle_id '
          '(simbolo:anchor:entry) com constantes do e2843b59, '
          'scripts/aceite_1_live_demo.py: prazo LLM = min(entry-12, anchor+119) '
          '(_prazo_llm_s :2286-2300; 12 = TOLERA_1_CANDLE_PRAZO_LLM_S :2265; '
          'tolerancia TOLERA_1_CANDLE_DEMO=True :2134; periodo 60 = '
          'CANDLE_PERIODO_S :157). Vale so com --universo-forex-25 '
          '(set_deadline :11992-11995). Legado/sem tolerancia: '
          'anchor+60+10 (CANDLE_ROLL_MARGEM_S :158) - nao usado aqui.',
          '- duracao: coleta_s = timing_etapas_s.coleta_s (>0; ciclos sem '
          'coleta ficam fora); ciclo_total_s = timing_etapas_s.ciclo_total_s '
          '(so na linha final da decisao; inclui a espera do candle). '
          'HIPOTESE: inicio da coleta ~ candle_ancora_utc; fim da decisao ~ '
          'ts_epoch da linha (+-1 s).',
          '- HIPOTESE (regra do relatorio, nao do log): invalido = reason_code '
          'iniciado em "invalid" ou com invalid_provedor/falha_clara; '
          'abstencao = reason_code "abstain"; missing = qualquer outro voto '
          'sem status available (missing, collect_timeout, '
          'model_unavailable...).',
          '- HIPOTESE: o mesmo voto repetido em varias linhas de gate do mesmo '
          'ciclo conta uma vez (chave run_id + cycle_id + conteudo).',
          '- Latencia p50/p95 por rank mais proximo (mesmo metodo de '
          'scripts/analise_llm_routes.py); com poucas amostras p95 = maximo.']
    return '\n'.join(o) + '\n'


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--cycle-log', action='append', required=True)
    ap.add_argument('--saida')
    args = ap.parse_args(argv)
    linhas, ruins = le_linhas(args.cycle_log)
    texto = renderiza(analisa(linhas), args.cycle_log, ruins)
    if args.saida:
        alvo = Path(args.saida).resolve()
        if alvo.suffix != '.md' or alvo in [Path(c).resolve()
                                            for c in args.cycle_log]:
            sys.stderr.write('saida_invalida\n')
            return 2
        alvo.write_text(texto, encoding='utf-8')
    else:
        sys.stdout.write(texto)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
