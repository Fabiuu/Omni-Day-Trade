"""Semeia o cache do estudo base M15 no work do trial ANTES do runner.

Uso (chamado pelo supervisor de producao, opcional): copia
<src>/frx*.json (ou <src>/base-study/frx*.json) para <dst>/base-study/,
validando o formato do cache do runner ({'date': 'YYYY-MM-DD', 'study':
{...}}). Nao toca motor/perfil/memoria; so grava em <dst>/base-study.

  python scripts/seed_base_study.py --src PASTA --dst WORK [--exige-hoje]

rc 0 = copiou >= 1 (e, com --exige-hoje, todos com a data de hoje UTC);
rc 2 = entrada invalida/nenhum arquivo; rc 3 = ha cache de dia anterior
(o runner o recalcularia na borda, anulando a medida separada).
Imprime um JSON {copiados, velhos, ignorados}.
"""
import argparse
import json
import re
import shutil
import sys
import time
from pathlib import Path

_NOME = re.compile(r'^frx[A-Z]{6}\.json$')
_MAX_BYTES = 4_000_000


def semeia(src, dst, hoje, exige_hoje=False):
    src = Path(src)
    base = src / 'base-study' if (src / 'base-study').is_dir() else src
    out = {'copiados': 0, 'velhos': 0, 'ignorados': 0}
    if not base.is_dir():
        return 2, out
    alvo = Path(dst) / 'base-study'
    for p in sorted(base.iterdir()):
        if not _NOME.match(p.name):
            continue
        try:
            if p.is_symlink() or p.stat().st_size > _MAX_BYTES:
                raise ValueError('arquivo')
            d = json.loads(p.read_text(encoding='utf-8'))
            if type(d) is not dict or type(d.get('study')) is not dict \
                    or type(d.get('date')) is not str:
                raise ValueError('formato')
        except (OSError, ValueError):
            out['ignorados'] += 1
            continue
        if d['date'] != hoje:
            out['velhos'] += 1
            if exige_hoje:
                continue
        alvo.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p, alvo / p.name)
        out['copiados'] += 1
    if out['copiados'] == 0:
        return 2, out
    if exige_hoje and out['velhos']:
        return 3, out
    return 0, out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--src', required=True)
    ap.add_argument('--dst', required=True)
    ap.add_argument('--exige-hoje', action='store_true')
    a = ap.parse_args(argv)
    rc, out = semeia(a.src, a.dst, time.strftime('%Y-%m-%d', time.gmtime()),
                     a.exige_hoje)
    print(json.dumps(out, sort_keys=True))
    return rc


if __name__ == '__main__':
    sys.exit(main())
