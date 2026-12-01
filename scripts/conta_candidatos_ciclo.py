"""Contador OFFLINE de candidatos por ciclo (pacote 5), so leitura do cycle-log.

Por vela (ancora do cycle_id simbolo:ancora:entry_s): quantos pares foram
avaliados (eventos com cycle_id valido), quantos CHEGARAM ao LLM (eventos com
'votes', isto e, depois do filtro numerico e do Tokei) e o histograma de
gate_reason dos que nao chegaram. So contagens; nenhum texto livre.
Saida: uma linha JSON por vela e um resumo (media e maximo de candidatos ao
LLM por vela). HIPOTESE: 'evento com votes' = chegou ao debate; o DRY de
domingo (af949326) nao grava contador proprio, este e derivado.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

_RE_CID = re.compile(r'^[A-Za-z0-9_]+:(\d+):(\d+)$')
_RE_GATE = re.compile(r'^[a-z0-9_:]{1,60}$')


def conta(linhas):
    velas = {}
    for raw in linhas:
        try:
            d = json.loads(raw)
        except Exception:
            continue
        if type(d) is not dict:
            continue
        cid = d.get('cycle_id')
        m = _RE_CID.match(cid) if type(cid) is str else None
        if m:
            v = velas.setdefault(int(m.group(1)), dict(
                avaliados=set(), com_llm=0, gates=Counter()))
            v['avaliados'].add(cid)
            continue
        if 'votes' in d and type(d.get('ts_epoch')) is int:
            # evento de votos sem cycle_id proprio: casa pela vela do
            # candle_ancora_utc quando existe
            anc = d.get('candle_ancora_utc')
            if type(anc) is int:
                v = velas.setdefault(anc, dict(
                    avaliados=set(), com_llm=0, gates=Counter()))
                v['com_llm'] += 1
            continue
        g = d.get('gate_reason')
        anc = d.get('candle_ancora_utc')
        if type(g) is str and _RE_GATE.match(g) and type(anc) is int:
            v = velas.setdefault(anc, dict(
                avaliados=set(), com_llm=0, gates=Counter()))
            v['gates'][g] += 1
    return velas


def resumo(velas):
    com = [v['com_llm'] for v in velas.values()]
    return {'velas': len(velas),
            'candidatos_llm_media': (round(sum(com) / len(com), 3)
                                     if com else None),
            'candidatos_llm_max': max(com) if com else None}


def main(argv=None, saida=sys.stdout):
    ap = argparse.ArgumentParser()
    ap.add_argument('cycle_log')
    a = ap.parse_args(argv)
    texto = Path(a.cycle_log).read_text(encoding='utf-8').splitlines()
    velas = conta(texto)
    for anc in sorted(velas):
        v = velas[anc]
        saida.write(json.dumps({'ancora': anc,
                                'avaliados': len(v['avaliados']),
                                'chegaram_ao_llm': v['com_llm'],
                                'gates': dict(v['gates'])},
                               sort_keys=True) + '\n')
    saida.write('# resumo: ' + json.dumps(resumo(velas), sort_keys=True) + '\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
