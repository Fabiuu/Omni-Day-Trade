"""Mapa de payout por par para o backtest (so leitura).

CONVENCAO UNICA (2026-12-02): o mapa inteiro e payout TOTAL
(stake+lucro, ex.: 1.85). Ordem: (1) log por borda (payouts-borda.jsonl,
mais recente por par; prefere payout_gross, payout_liquido legado vira
total = taxa+1); (2) payout ATUAL do seletor de 25 pares, lido do campo
candidatos_payouts do cycle-log (gross = total; 1.71 = stake+lucro), so
com usar_seletor=True; (3) payout REGISTRADO nas operacoes liquidadas
(lucro medio das vitorias / perda media = taxa -> total+1); (4) ultimo
recurso PAYOUT_PADRAO 1.75 (ordem registrada 03/12: mesma regua do piso
vivo forex_min_payout_total; antes 1.85, mais otimista que o vivo), e o
par entra na lista 'padrao' para o relatorio AVISAR e contar. Nunca
grava nada.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

# Ordem registrada 03/12: o padrao DERIVA do piso vivo (fonte unica de
# verdade = config.forex_min_payout_total; mesmo padrao do orchestrator).
# Antes era literal 1.85, mais otimista que o vivo.
from engine.config import Settings as _Settings

PAYOUT_PADRAO = float(
    _Settings.model_fields['forex_min_payout_total'].default)  # TOTAL
_PAR = re.compile(r'^frx[A-Z]{6}$')


def _total(gross):
    """gross ja e o payout TOTAL (1.0 < g <= 3.0); fora disso None."""
    if type(gross) in (int, float) and not isinstance(gross, bool) \
            and 1.0 < gross <= 3.0:
        return round(float(gross), 6)
    return None


def _liquido(gross):
    """Legado: gross -> taxa g-1; fora da faixa None."""
    t = _total(gross)
    return round(t - 1.0, 6) if t is not None else None


def do_cycle_log(work_root, max_bytes=4_000_000):
    """{par: payout TOTAL} do cycle-log (cauda), mais recente vence."""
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
                tot = _total(float(v))
            except ValueError:
                tot = None
            if tot is not None:
                mapa[par] = tot
    return mapa


def do_log_borda(work_root, max_bytes=4_000_000):
    """{par: payout TOTAL} de work/payouts-borda.jsonl (append-only do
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
        tot = _total(d.get('payout_gross'))
        if tot is None:
            liq = d.get('payout_liquido')
            if type(liq) in (int, float) and not isinstance(liq, bool) \
                    and 0.0 < liq <= 2.0:
                tot = round(1.0 + float(liq), 6)  # taxa -> TOTAL
        if tot is None:
            continue
        if par not in ep or e >= ep[par]:
            ep[par], mapa[par] = e, tot
    return mapa


def dos_registros(ops):
    """{par: payout TOTAL} das ops liquidadas (precisa de >=1 vitoria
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
                out[s] = round(1.0 + liq, 6)  # taxa -> TOTAL
    return out


def monta(work_root, pares, ops=(), usar_seletor=True):
    """(mapa, fontes, padrao): fontes[par] in {'borda','seletor',
    'registrado','padrao'}. Ordem: log por borda (mais recente), depois
    seletor do cycle-log (so se usar_seletor), depois ops, depois o
    PAYOUT_PADRAO TOTAL 1.75 (par entra em 'padrao' para o relatorio
    AVISAR e contar). Convencao unica: o mapa inteiro e payout TOTAL."""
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
