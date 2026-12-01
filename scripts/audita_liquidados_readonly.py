"""Auditoria SOMENTE LEITURA dos contratos liquidados (v22x37r).

Cruza run.sqlite (order_intents) + ops/ (legado e _dias) e, se dado,
o historico da Deriv (profit_table exportado em JSON). Nao escreve no
banco nem em work_root, nao abre rede, nao le token. A saida (--out) e um
arquivo novo FORA do banco e do work_root; sem token nem payload bruto.

Uso:
  python scripts/audita_liquidados_readonly.py --db <run.sqlite> \
      --work-root <work> [--deriv-json <profit_table.json>] --out <rel.json>
"""
import argparse
import json
import sqlite3
import sys
from pathlib import Path


def _ops(work_root):
    """Retorna dict contrato->op e, em '__ilegiveis__' / '__ignorados__',
    arquivos ilegiveis (ops_ilegivel) e que nao sao operacao
    (ignorado_nao_operacao, ex.: audit de feed). Aceita dict e lista."""
    achados = {}
    ilegiveis, ignorados = [], []
    raiz = Path(work_root) / 'ops'
    if raiz.is_dir():
        for arq in sorted(raiz.rglob('*.json')):
            try:
                d = json.loads(arq.read_text(encoding='utf-8'))
            except Exception as exc:
                ilegiveis.append(dict(arq=arq.name, motivo='ops_ilegivel',
                                      erro=type(exc).__name__))
                continue
            itens = d if isinstance(d, list) else [d]
            achou = False
            for item in itens:
                oid = (item.get('operation_id')
                       if isinstance(item, dict) else None)
                if isinstance(oid, str) and oid.startswith('op:'):
                    achou = True
                    achados[oid[3:]] = dict(result=item.get('result'),
                                            profit=item.get('profit'))
            if not achou:
                ignorados.append(dict(
                    arq=arq.name, motivo='ignorado_nao_operacao'))
    achados['__ilegiveis__'] = ilegiveis
    achados['__ignorados__'] = ignorados
    return achados


def _db(db_path):
    uri = 'file:%s?mode=ro' % Path(db_path).resolve().as_posix()
    c = sqlite3.connect(uri, uri=True)
    try:
        c.execute('PRAGMA query_only=1')
        linhas = c.execute(
            'SELECT contract_id, state, settle_status, settle_profit '
            'FROM order_intents WHERE contract_id IS NOT NULL').fetchall()
    finally:
        c.close()
    return {str(r[0]): dict(state=r[1], status=r[2], profit=r[3])
            for r in linhas}


def _deriv(path):
    dados = json.loads(Path(path).read_text(encoding='utf-8'))
    if isinstance(dados, dict):
        dados = (dados.get('profit_table') or {}).get('transactions', [])
    saida = {}
    for t in dados:
        try:
            saida[str(t['contract_id'])] = round(
                float(t['sell_price']) - float(t['buy_price']), 2)
        except (KeyError, TypeError, ValueError):
            continue
    return saida


def _igual(a, b):
    try:
        return abs(float(a) - float(b)) < 0.005
    except (TypeError, ValueError):
        return False


def auditar(db_path, work_root, deriv_json=None):
    db, ops = _db(db_path), _ops(work_root)
    ilegiveis = ops.pop('__ilegiveis__', [])
    ignorados = ops.pop('__ignorados__', [])
    deriv = _deriv(deriv_json) if deriv_json else None
    ids = set(db) | set(ops) | set(deriv or ())
    div = []
    for cid in sorted(ids):
        d, o = db.get(cid), ops.get(cid)
        motivos = []
        if d is None:
            motivos.append('ausente_no_banco')
        elif d['status'] is None or d['profit'] is None:
            motivos.append('banco_sem_liquidacao')
        if o is None:
            motivos.append('ausente_em_ops')
        if d and o and d['profit'] is not None and not _igual(
                d['profit'], o['profit']):
            motivos.append('banco_diverge_de_ops')
        if deriv is not None:
            if cid not in deriv:
                motivos.append('ausente_na_deriv')
            else:
                for nome, v in (('banco', d and d['profit']),
                                ('ops', o and o['profit'])):
                    if v is not None and not _igual(v, deriv[cid]):
                        motivos.append(nome + '_diverge_da_deriv')
        if motivos:
            div.append(dict(contract_id=cid, motivos=motivos,
                            banco=d, ops=o,
                            deriv_profit=(deriv or {}).get(cid)))
    return dict(total_banco=len(db), total_ops=len(ops),
                ignorados=ignorados,
                total_deriv=None if deriv is None else len(deriv),
                ilegiveis=ilegiveis, divergencias=div,
                ok=not div and not ilegiveis)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', required=True)
    ap.add_argument('--work-root', required=True)
    ap.add_argument('--deriv-json')
    ap.add_argument('--out', required=True)
    a = ap.parse_args(argv)
    saida = Path(a.out).resolve()
    for proibido in (Path(a.db).resolve().parent, Path(a.work_root).resolve()):
        if proibido in saida.parents:
            print('SAIDA_DENTRO_DE_DADOS_PROIBIDA')
            return 2
    rel = auditar(a.db, a.work_root, a.deriv_json)
    saida.write_text(json.dumps(rel, indent=1, sort_keys=True),
                     encoding='utf-8')
    print(json.dumps(dict(ok=rel['ok'], banco=rel['total_banco'],
                          ops=rel['total_ops'], deriv=rel['total_deriv'],
                          divergencias=len(rel['divergencias']))))
    return 0 if rel['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
