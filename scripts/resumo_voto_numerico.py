"""Resumo por borda do voto NUMERICO (Kairo, papel analyst_technical).
So leitura de work/votes-*.jsonl e work/cycle-log.jsonl; nada e gravado
no work. Criterio do soak (decisão registrada): >=10 bordas com o voto
numerico registrado (direcao, score, se entrou no quorum).

Por borda (cycle_id): ts, par (do cycle-log), direcao, score (a confianca
do voto), status, reason_code e entrou_quorum = voto disponivel com
confianca > 0 (mesma regra do quorum direcional, directional_selection).
Uso: python scripts/resumo_voto_numerico.py --work-root <work> [--json]
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys

PAPEL = 'analyst_technical'
MINIMO_SOAK = 10
NOTA_QUORUM = ('entrou_quorum e CALCULADO por este resumo pela regra (voto '
               'disponivel com confianca > 0), nao e um campo gravado no log.')


def _linhas(caminho):
    try:
        with open(caminho, 'r', encoding='utf-8', errors='replace') as fh:
            for ln in fh:
                try:
                    d = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(d, dict):
                    yield d
    except OSError:
        return


def _num(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v)


def resumo(work_root):
    pares = {}
    for d in _linhas(os.path.join(work_root, 'cycle-log.jsonl')):
        cid, sym = d.get('cycle_id'), d.get('symbol')
        if isinstance(cid, str) and isinstance(sym, str):
            pares[cid] = sym
    bordas = []
    vistos = set()
    for arq in sorted(glob.glob(os.path.join(work_root, 'votes-*.jsonl'))):
        for d in _linhas(arq):
            cid = d.get('cycle_id')
            votes = d.get('votes')
            if not isinstance(cid, str) or not isinstance(votes, dict):
                continue
            v = votes.get(PAPEL)
            if not isinstance(v, dict) or cid in vistos:
                continue
            vistos.add(cid)
            conf = _num(v.get('confidence'))
            status = v.get('status')
            bordas.append({
                'ts': d.get('ts'), 'cycle_id': cid,
                'symbol': pares.get(cid),
                'direcao': v.get('direction'), 'score': conf,
                'status': status, 'reason_code': v.get('reason_code'),
                'entrou_quorum': bool(status == 'available'
                                      and conf is not None and conf > 0)})
    n_q = sum(1 for b in bordas if b['entrou_quorum'])
    return {'papel': PAPEL, 'nota_entrou_quorum': NOTA_QUORUM,
            'bordas_com_voto_registrado': len(bordas),
            'bordas_que_entraram_no_quorum': n_q,
            'criterio_soak_minimo': MINIMO_SOAK,
            'criterio_soak_atingido': len(bordas) >= MINIMO_SOAK,
            'bordas': bordas}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--work-root', required=True)
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args(argv)
    r = resumo(a.work_root)
    if a.json:
        print(json.dumps(r, ensure_ascii=True, sort_keys=True))
        return 0
    print('Voto numerico (%s): %d bordas com voto registrado, %d entraram '
          'no quorum, criterio soak >=%d: %s' % (
              r['papel'], r['bordas_com_voto_registrado'],
              r['bordas_que_entraram_no_quorum'], MINIMO_SOAK,
              'ATINGIDO' if r['criterio_soak_atingido'] else 'NAO atingido'))
    print('Nota: ' + NOTA_QUORUM)
    for b in r['bordas']:
        print('  %s %s %s dir=%s score=%s status=%s quorum=%s' % (
            b['ts'], b['symbol'], b['cycle_id'], b['direcao'], b['score'],
            b['status'], 'sim' if b['entrou_quorum'] else 'nao'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
