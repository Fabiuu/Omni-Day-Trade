"""Medicao OFFLINE das issues 372 e 432 sobre artefatos que ja rodaram.

Issue 372: conta os eventos payout_conf_ausente (sombra_vetaria) e
payout_conf_insuficiente do cycle-log, a fracao de candidatos afetados
pela alternativa de vetar sem confianca e o breakeven medio dos
afetados. NAO decide nada: o criterio de amostra citado e o proposto
em docs/RECONCILIACAO_59_61_63_POS35.md, ainda nao adotado; a decisao
segue do dono com amostra DEMO. O desfecho (acerto/P-L) dos que
seriam vetados NAO e calculado: o evento payout_conf_ausente e
gravado antes da persistencia da decisao e nao carrega chave de
ligacao com a liquidacao - juntar por simbolo/hora seria inventar
campo. Sai None com o motivo, nunca numero fabricado.

Issue 432: confere a ordem monotonica (mono_ns do cycle-log e
_mono_ns do journal) e lista a sequencia dos eventos relevantes
(recibo/STOP/liquidacao/drain) nessa ordem, para a prova de campo da
proxima longa DEMO nao depender de leitura manual dos artefatos.

Somente leitura: nenhum arquivo e escrito, nenhuma ordem e enviada.
Uso:
  python scripts/medicao_issues_372_432.py CYCLE_LOG [CYCLE_LOG ...]
  python scripts/medicao_issues_372_432.py --journal OMNI_DB [CYCLE_LOG ...]
"""
from __future__ import annotations

import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path

# Criterio PROPOSTO para a issue 372 (docs de reconciliacao), nao adotado.
AMOSTRA_PROPOSTA_372 = 100
_RELEVANTES_432 = ('stop', 'settle', 'liquid', 'recibo', 'drain', 'halt')
_TETO_SEQUENCIA = 200


def _num(v):
    if type(v) in (int, float) and not isinstance(v, bool):
        f = float(v)
        if f == f and f not in (float('inf'), float('-inf')):
            return f
    return None


def _eventos(linhas):
    for raw in linhas:
        try:
            d = json.loads(raw)
        except (ValueError, TypeError):
            continue
        if type(d) is dict:
            yield d


def conta_372(linhas):
    ausente = insuficiente = 0
    por_simbolo = Counter()
    payouts, exigidas = [], []
    for d in _eventos(linhas):
        motivo = d.get('gate_reason')
        if motivo == 'payout_conf_insuficiente':
            insuficiente += 1
        elif motivo == 'payout_conf_ausente':
            ausente += 1
            if type(d.get('symbol')) is str:
                por_simbolo[d['symbol']] += 1
            p = _num(d.get('payout'))
            if p is not None and p > 1.0:
                payouts.append(p)
            e = _num(d.get('confianca_exigida'))
            if e is not None:
                exigidas.append(e)
    gate = ausente + insuficiente
    return {
        'payout_conf_ausente': ausente,
        'payout_conf_insuficiente': insuficiente,
        'eventos_gate_payout': gate,
        'pct_ausente_sobre_gate': (round(100.0 * ausente / gate, 2)
                                   if gate else None),
        'ausente_por_simbolo': dict(sorted(por_simbolo.items())),
        'payout_medio_ausente': (round(sum(payouts) / len(payouts), 4)
                                 if payouts else None),
        # breakeven medio = media de 1/payout (retorno total), sem margem.
        'breakeven_medio_ausente': (
            round(sum(1.0 / p for p in payouts) / len(payouts), 4)
            if payouts else None),
        'confianca_exigida_media': (
            round(sum(exigidas) / len(exigidas), 4) if exigidas else None),
        'amostra_criterio_proposto': {
            'alvo': AMOSTRA_PROPOSTA_372,
            'afetados': ausente,
            'atingido': ausente >= AMOSTRA_PROPOSTA_372,
            'adotado': False,
        },
        # Checklist do criterio proposto (issue 372), sem adotar:
        # amostra e breakeven medidos; desfecho indisponivel (acima).
        'criterio': {
            'adotado': False,
            'amostra_minima_atingida': ausente >= AMOSTRA_PROPOSTA_372,
            'pct_afetados_medido': gate > 0,
            'breakeven_medido': bool(payouts),
            'desfecho_dos_que_seriam_vetados': None,
            'desfecho_motivo': 'sem chave de ligacao evento-liquidacao',
            'decisao_pendente_do_dono': True,
        },
    }


def _relevante(texto):
    return type(texto) is str and any(t in texto for t in _RELEVANTES_432)


def _prova_campo_432(textos, com_mono, inversoes):
    # Criterio de fechamento da issue 432: ordem recibo/STOP/
    # liquidacao conferivel na longa DEMO. Completa so com os tres
    # tipos presentes, mono em tudo e zero inversao - artefato sem
    # STOP (ex.: janela sem parada) nao prova a corrida.
    juntos = ' '.join(textos)
    tem = {
        'recibo': 'recibo' in juntos,
        'stop': ('stop' in juntos or 'halt' in juntos),
        'liquidacao': ('liquid' in juntos or 'settle' in juntos),
    }
    monotonica = com_mono > 0 and inversoes == 0
    return {
        **{'tem_' + k: v for k, v in tem.items()},
        'ordem_monotonica': monotonica,
        'completa': monotonica and all(tem.values()),
    }


def ordem_432_cycle(linhas):
    com = sem = inversoes = 0
    anterior = None
    relevantes = []
    for d in _eventos(linhas):
        mono = d.get('mono_ns')
        if type(mono) is not int:
            sem += 1
            continue
        com += 1
        if anterior is not None and mono < anterior:
            inversoes += 1
        anterior = mono
        if _relevante(d.get('gate_reason')):
            relevantes.append({'mono_ns': mono,
                               'gate_reason': d['gate_reason'],
                               'symbol': d.get('symbol')})
    relevantes.sort(key=lambda r: r['mono_ns'])
    return {
        'linhas_com_mono_ns': com,
        'linhas_sem_mono_ns': sem,
        'inversoes_adjacentes': inversoes,
        'relevantes': len(relevantes),
        'sequencia_relevante': relevantes[:_TETO_SEQUENCIA],
        'sequencia_truncada': len(relevantes) > _TETO_SEQUENCIA,
        'prova_campo': _prova_campo_432(
            [r['gate_reason'] for r in relevantes], com, inversoes),
    }


def ordem_432_journal(db_path):
    uri = 'file:%s?mode=ro' % Path(db_path).absolute().as_posix()
    conn = sqlite3.connect(uri, uri=True)
    try:
        rows = conn.execute(
            'SELECT id, kind, payload FROM journal ORDER BY id').fetchall()
    finally:
        conn.close()
    com = sem = inversoes = 0
    anterior = None
    kinds = Counter()
    relevantes = []
    for _id, kind, payload in rows:
        kinds[kind] += 1
        try:
            corpo = json.loads(payload)
        except (ValueError, TypeError):
            corpo = None
        mono = corpo.get('_mono_ns') if type(corpo) is dict else None
        if type(mono) is not int:
            sem += 1
            continue
        com += 1
        if anterior is not None and mono < anterior:
            inversoes += 1
        anterior = mono
        if _relevante(kind):
            relevantes.append({'mono_ns': mono, 'kind': kind})
    relevantes.sort(key=lambda r: r['mono_ns'])
    return {
        'linhas_journal': len(rows),
        'com_mono_ns': com,
        'sem_mono_ns': sem,
        'inversoes_adjacentes': inversoes,
        'kinds': dict(sorted(kinds.items())),
        'relevantes': len(relevantes),
        'sequencia_relevante': relevantes[:_TETO_SEQUENCIA],
        'sequencia_truncada': len(relevantes) > _TETO_SEQUENCIA,
        'prova_campo': _prova_campo_432(
            [r['kind'] for r in relevantes], com, inversoes),
    }


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ('-h', '--help'):
        print(__doc__)
        return 0
    journal = None
    if '--journal' in args:
        i = args.index('--journal')
        journal = args[i + 1]
        del args[i:i + 2]
    linhas = []
    for a in args:
        linhas += Path(a).read_text(encoding='utf-8').splitlines()
    saida = {'issue_372': conta_372(linhas),
             'issue_432_cycle_log': ordem_432_cycle(linhas)}
    if journal:
        saida['issue_432_journal'] = ordem_432_journal(journal)
    print(json.dumps(saida, indent=1, sort_keys=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())
