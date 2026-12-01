"""Mapa de payout por par para o backtest (so leitura).

Ordem (assistente): log por borda (payouts-borda.jsonl, mais recente
por par), depois ops, depois 0.85 avisado. O cycle-log (seletor) so
vale com usar_seletor=True (padrao antigo). Antes: (1) payout ATUAL do seletor de 25 pares, lido do campo
candidatos_payouts do cycle-log (gross: 1.71 = stake + lucro, vira
liquido 0.71); a linha mais recente de cada par vence; (2) payout
REGISTRADO nas operacoes liquidadas (lucro medio das vitorias / perda
media); (3) ultimo recurso PAYOUT_PADRAO, e o par entra na lista
'padrao' para o relatorio AVISAR. Nunca grava nada.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

PAYOUT_PADRAO = 0.85
_PAR = re.compile(r'^frx[A-Z]{6}$')


def _liquido(gross):
    """gross (1.0 < g <= 3.0) -> liquido g-1; fora disso None."""
    if type(gross) in (int, float) and not isinstance(gross, bool) \
            and 1.0 < gross <= 3.0:
        return round(float(gross) - 1.0, 6)
    return None


def do_cycle_log(work_root, max_bytes=4_000_000):
    """{par: payout liquido} do cycle-log (cauda), mais recente vence."""
    mapa = {}
    try:
        p = Path(work_root) / 'cycle-log.jsonl'
        with open(p, 'rb') as f:
            f.seek(0, 2)
            tam = f.tell()
            f.seek(max(0, tam - max_bytes))
            texto = f.read().decode('utf-8', errors='replace')
    except OSError:
        return mapa
    for ln in texto.splitlines():
        if 'candidatos_payouts' not in ln:
            continue
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        cand = d.get('candidatos_payouts') if type(d) is dict else None
        if type(cand) is not str:
            continue
        for parte in cand.split(','):
            par, _, v = parte.partition('=')
            if not _PAR.match(par):
                continue  # a ultima parte pode vir truncada
            try:
                liq = _liquido(float(v))
            except ValueError:
                liq = None
            if liq is not None:
                mapa[par] = liq
    return mapa


def do_log_borda(work_root, max_bytes=4_000_000):
    """{par: payout liquido} de work/payouts-borda.jsonl (append-only do
    runner); a linha de maior epoch de cada par vence. So leitura."""
    mapa, ep = {}, {}
    try:
        p = Path(work_root) / 'payouts-borda.jsonl'
        with open(p, 'rb') as f:
            f.seek(0, 2)
            tam = f.tell()
            f.seek(max(0, tam - max_bytes))
            texto = f.read().decode('utf-8', errors='replace')
    except OSError:
        return mapa
    for ln in texto.splitlines():
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        if type(d) is not dict:
            continue
        par, e = d.get('symbol'), d.get('epoch')
        if type(par) is not str or not _PAR.match(par):
            continue
        if type(e) not in (int, float) or isinstance(e, bool):
            continue
        liq = d.get('payout_liquido')
        if type(liq) not in (int, float) or isinstance(liq, bool) \
                or not 0.0 < liq <= 2.0:
            liq = _liquido(d.get('payout_gross'))
        if liq is None:
            continue
        if par not in ep or e >= ep[par]:
            ep[par], mapa[par] = e, round(float(liq), 6)
    return mapa


def dos_registros(ops):
    """{par: payout liquido} das ops liquidadas (precisa de >=1 vitoria
    e >=1 derrota do par; senao o par fica de fora)."""
    g = {}
    for d in ops:
        s = d.get('symbol')
        pr = d.get('profit')
        if type(s) is not str or type(pr) not in (int, float):
            continue
        if d.get('result') == 'win' and pr > 0:
            g.setdefault(s, ([], []))[0].append(pr)
        elif d.get('result') == 'loss' and pr < 0:
            g.setdefault(s, ([], []))[1].append(-pr)
    out = {}
    for s, (w, ls) in g.items():
        if w and ls:
            liq = (sum(w) / len(w)) / (sum(ls) / len(ls))
            if 0.3 <= liq <= 2.0:
                out[s] = round(liq, 6)
    return out


def monta(work_root, pares, ops=(), usar_seletor=True):
    """(mapa, fontes, padrao): fontes[par] in {'borda','seletor',
    'registrado','padrao'}. Ordem: log por borda (mais recente), depois
    seletor do cycle-log (so se usar_seletor), depois ops, depois 0.85
    (par entra em 'padrao' para o relatorio AVISAR)."""
    borda = do_log_borda(work_root)
    atual = do_cycle_log(work_root) if usar_seletor else {}
    reg = dos_registros(list(ops))
    mapa, fontes, padrao = {}, {}, []
    for s in pares:
        if s in borda:
            mapa[s], fontes[s] = borda[s], 'borda'
        elif s in atual:
            mapa[s], fontes[s] = atual[s], 'seletor'
        elif s in reg:
            mapa[s], fontes[s] = reg[s], 'registrado'
        else:
            mapa[s], fontes[s] = PAYOUT_PADRAO, 'padrao'
            padrao.append(s)
    return mapa, fontes, sorted(padrao)
