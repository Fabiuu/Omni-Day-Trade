"""Medicao OFFLINE do gate numerico (pacote 5, desenho opt-in, NAO no runner).

Gate: o debate de LLM so roda quando analyst_technical e timemachine (ambos
numericos, sem LLM) votam a MESMA direcao; se discordam ou algum se abstem, o
ciclo vira NO_TRADE barato, sem chamar LLM. Aqui, sobre um cycle-log que JA
rodou com LLM, conta por evento 'votes' (um por candidato avaliado):
 - concordam / discordam / algum_abstem (abstencao = status != available
   ou lado fora de CALL/PUT);
 - em cada classe, quantos ENTRARIAM (seletor real, regra 7 de 8 e 5 de 8,
   pesos todos 1 = HIPOTESE, igual ao contrafactual_quorum);
 - entradas que o gate CORTARIA = entram nas classes discordam/algum_abstem.
 - chamadas LLM poupadas (hipotese: 6 por candidato cortado).
So contagens; nenhum texto. Amostra pequena, nao prova estatistica.
Uso: python scripts/conta_gate_numerico.py CYCLE_LOG [CYCLE_LOG ...]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import contrafactual_quorum as cq  # noqa: E402

LLM_POR_CANDIDATO = 6   # favor, contra, news, multiround, risk, synthesis


def _lado_ok(v):
    if type(v) is not dict or v.get('status') != 'available':
        return None
    lado = cq._lado(v)
    return lado if lado in ('CALL', 'PUT') else None


def classe(votes):
    t = _lado_ok((votes or {}).get('analyst_technical'))
    m = _lado_ok((votes or {}).get('timemachine'))
    if t is None or m is None:
        return 'algum_abstem'
    return 'concordam' if t == m else 'discordam'


def conta(linhas):
    out = {c: dict(candidatos=0, entraria_7de8=0, entraria_5de8=0)
           for c in ('concordam', 'discordam', 'algum_abstem')}
    vistos = set()
    for raw in linhas:
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        v = d.get('votes') if type(d) is dict else None
        if type(v) is not dict:
            continue
        chave = (d.get('symbol'), d.get('ts_epoch'),
                 d.get('candle_ancora_utc'))
        if None not in chave:
            if chave in vistos:
                continue          # duplicata nao conta como candidato novo
            vistos.add(chave)
        c = out[classe(v)]
        c['candidatos'] += 1
        recs = cq.registros(v)
        if cq.seleciona(recs, False).result in ('CALL', 'PUT'):
            c['entraria_7de8'] += 1
        if cq.seleciona(recs, True).result in ('CALL', 'PUT'):
            c['entraria_5de8'] += 1
    cortados = [out['discordam'], out['algum_abstem']]
    out['gate'] = dict(
        candidatos=sum(o['candidatos'] for o in out.values()
                       if 'entraria_5de8' in o),
        passam_ao_llm=out['concordam']['candidatos'],
        cortados=sum(c['candidatos'] for c in cortados),
        entradas_cortadas_7de8=sum(c['entraria_7de8'] for c in cortados),
        entradas_cortadas_5de8=sum(c['entraria_5de8'] for c in cortados),
        chamadas_llm_poupadas_hipotese=LLM_POR_CANDIDATO * sum(
            c['candidatos'] for c in cortados))
    return out


def diagnostico(linhas):
    """Histograma so de contagens para technical/timemachine: chave
    'agente|status|lado|reason_code' (valores fora de um conjunto curto
    e conhecido viram 'outro'; nenhum conteudo do log sai)."""
    stat_ok = {'available', 'unavailable', 'None'}
    lado_ok = {'CALL', 'PUT', 'BUY', 'SELL', 'WAIT', 'None'}
    rc_ok = {'abstain', 'esperar', 'missing', 'timeout', 'quota_exceeded',
             'model_unavailable', 'invalid_response', 'not_applicable',
             'analyzing', 'collect_timeout', 'agent_error', 'call', 'put',
             'None'}
    h = {}
    ausentes = 0
    for raw in linhas:
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        v = d.get('votes') if type(d) is dict else None
        if type(v) is not dict:
            continue
        for ag in ('analyst_technical', 'timemachine'):
            x = v.get(ag)
            if type(x) is not dict:
                ausentes += 1
                continue

            def lim(val, ok):
                t = str(val)
                return t if t in ok else 'outro'
            k = '|'.join((ag, lim(x.get('status'), stat_ok),
                          lim(cq._lado(x), lado_ok),
                          lim(x.get('reason_code'), rc_ok)))
            h[k] = h.get(k, 0) + 1
    h['chave_ausente_no_votes'] = ausentes
    return h


def matriz(linhas):
    """Contagem SEPARADA por candidato (mesma dedup de conta): tecnico
    disponivel/abstem x TM disponivel/abstem (2x2), concordam/discordam
    quando os dois disponiveis, e o gate alternativo 'corta so se os dois
    disponiveis discordarem' (entradas cortadas e chamadas LLM poupadas,
    hipotese 6 por candidato). Disponivel = status available com lado
    CALL/PUT (o mesmo criterio de classe())."""
    m = {k: 0 for k in ('tec_disp_tm_disp', 'tec_disp_tm_abstem',
                        'tec_abstem_tm_disp', 'tec_abstem_tm_abstem')}
    par = dict(concordam=0, discordam=0)
    cand = 0
    corta = dict(candidatos=0, entraria_7de8=0, entraria_5de8=0)
    vistos = set()
    for raw in linhas:
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        v = d.get('votes') if type(d) is dict else None
        if type(v) is not dict:
            continue
        chave = (d.get('symbol'), d.get('ts_epoch'),
                 d.get('candle_ancora_utc'))
        if None not in chave:
            if chave in vistos:
                continue
            vistos.add(chave)
        cand += 1
        t = _lado_ok(v.get('analyst_technical'))
        x = _lado_ok(v.get('timemachine'))
        m['tec_%s_tm_%s' % ('disp' if t else 'abstem',
                            'disp' if x else 'abstem')] += 1
        if t and x:
            par['concordam' if t == x else 'discordam'] += 1
            if t != x:
                recs = cq.registros(v)
                corta['candidatos'] += 1
                if cq.seleciona(recs, False).result in ('CALL', 'PUT'):
                    corta['entraria_7de8'] += 1
                if cq.seleciona(recs, True).result in ('CALL', 'PUT'):
                    corta['entraria_5de8'] += 1
    return dict(candidatos=cand, matriz_2x2=m, quando_os_dois_disponiveis=par,
                gate_alternativo=dict(
                    cortados=corta['candidatos'],
                    passam_ao_llm=cand - corta['candidatos'],
                    entradas_cortadas_7de8=corta['entraria_7de8'],
                    entradas_cortadas_5de8=corta['entraria_5de8'],
                    chamadas_llm_poupadas_hipotese=(
                        LLM_POR_CANDIDATO * corta['candidatos'])))


def main(argv=None):
    arq = list(sys.argv[1:] if argv is None else argv)
    diag = '--diag' in arq
    arq = [x for x in arq if x != '--diag']
    linhas = []
    for a in arq:
        linhas += Path(a).read_text(encoding='utf-8').splitlines()
    if diag:
        saida = dict(matriz=matriz(linhas), diagnostico=diagnostico(linhas))
    else:
        saida = conta(linhas)
    print(json.dumps(saida, indent=1, sort_keys=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())
