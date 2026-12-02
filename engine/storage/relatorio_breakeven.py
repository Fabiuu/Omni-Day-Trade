"""(i) Medicao honesta: acerto vs break-even 1/payout_total com IC. SOMENTE LEITURA.

Agrupa as ordens liquidadas por par, hora (UTC) e par x hora. O payout do
segmento e o payout TOTAL MEDIO COTADO na decisao (decisions.payout = retorno
bruto, stake + lucro; convencao confirmada no banco real) das ordens do
segmento; payout ausente ou invalido na decisao deixa a ordem fora da media
e, sem nenhum payout valido, o segmento fica sem veredito (nunca inventa). Veredito: 'acima' se o limite inferior
do IC de Wilson passa o break-even, 'abaixo' se o limite superior fica
abaixo dele, senao 'inconclusivo'. Medir nao e prometer lucro.
"""
from __future__ import annotations

import math
import sqlite3
from datetime import datetime, timezone
from typing import Dict, List

from engine.storage.medidor_estatistica import breakeven, resumo

MIN_N_VEREDITO = 30


def _payout_valido(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    # payout_total tem de ser > 1; valor <= 1 e invalido ou taxa contaminada
    return v if math.isfinite(v) and v > 1 else None


def le_operacoes(conn: sqlite3.Connection) -> List[dict]:
    rows = conn.execute(
        "SELECT oi.idempotency_key, s.symbol, oi.settle_profit, d.payout, "
        "oi.settle_epoch FROM order_intents oi "
        "JOIN decisions d ON d.id = oi.decision_id "
        "JOIN signals s ON s.id = d.signal_id "
        "WHERE oi.state = 'settled' AND oi.settle_profit IS NOT NULL").fetchall()
    ops = []
    for key, symbol, profit, payout, epoch in rows:
        try:
            p = float(profit)
            hora = datetime.fromtimestamp(int(epoch), tz=timezone.utc).hour
        except (TypeError, ValueError, OverflowError, OSError):
            continue
        if not math.isfinite(p):
            continue
        ops.append({'id': key, 'par': symbol, 'hora': hora, 'win': p > 0,
                    'payout': _payout_valido(payout)})
    return ops


def _segmento(ops: List[dict]) -> dict:
    n = len(ops)
    r = resumo(sum(1 for o in ops if o['win']), n)
    pays = [o['payout'] for o in ops if o['payout'] is not None]
    r['payout_medio'] = (sum(pays) / len(pays)) if pays else None
    if r['payout_medio'] is None:
        r['breakeven'] = None
        r['veredito'] = 'sem_payout'
    else:
        r['breakeven'] = breakeven(r['payout_medio'])
        if n < MIN_N_VEREDITO:
            r['veredito'] = 'amostra_curta'
        elif r['ic_inf'] > r['breakeven']:
            r['veredito'] = 'acima'
        elif r['ic_sup'] < r['breakeven']:
            r['veredito'] = 'abaixo'
        else:
            r['veredito'] = 'inconclusivo'
    return r


def relatorio(ops: List[dict]) -> Dict[str, dict]:
    grupos: Dict[str, Dict[str, list]] = {'global': {'todas': list(ops)},
                                          'par': {}, 'hora': {}, 'par_hora': {}}
    for o in ops:
        grupos['par'].setdefault(o['par'], []).append(o)
        grupos['hora'].setdefault('%02d' % o['hora'], []).append(o)
        grupos['par_hora'].setdefault('%s@%02d' % (o['par'], o['hora']), []).append(o)
    return {eixo: {k: _segmento(v) for k, v in sorted(g.items())}
            for eixo, g in grupos.items()}
