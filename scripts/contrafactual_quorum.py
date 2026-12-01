"""CONTRAFACTUAL offline: reprocessa ciclos de um cycle-log no seletor real.

Leitura apenas. Para cada linha do cycle-log (campo 'votes' por agente:
direction, confidence, status, reason_code) monta os registros e roda o
seletor forex_v1 do repo em duas regras: legado (7 de 8) e 5 de 8.
Pesos: TODOS iguais a 1 (HIPOTESE: os pesos efetivos do soak nao estao no
cycle-log). Saida: CSV so numerico/ids (arquivo, linha, ts, A, CALL, PUT,
ausentes, resultado por regra). Nenhum texto de rationale, nenhuma chave.
AMOSTRA PEQUENA, so indicacao; NAO e resultado real.
Uso: python contrafactual_quorum.py CYCLE_LOG [CYCLE_LOG ...]
     python contrafactual_quorum.py --par CYCLE_LOG RUN_SQLITE [--par ...]
     (modo --par: 3 colunas por ciclo: regra 7 de 8, regra 5 de 8, vela)
Vela (regra lida do codigo; aproximacao por velas de 60 s porque os ticks
estao vazios): duracao 15 min, CALL/PUT (engine/data/forex_proposal.py:
149-153). Entrada = primeiro tick estritamente apos a decisao; saida =
primeiro tick em [entrada+900, +5 s]; CALL ganha se saida > entrada, PUT se
saida < entrada, igual = void/empate (engine/agents/paper_reconciler.py:
79-97; engine/jobs/paper_cycle.py:115-127). Aproximacao: entrada = open da
vela de 60 s que comeca em entry_s; saida = open da vela que comeca em
entry_s + 900. HIPOTESE: decisao ~ entry_s e o primeiro tick de cada vela ~
seu open (erro de poucos segundos de preco). A liquidacao REAL da DEMO e do
corretor (proposal_open_contract/profit_table), nao calculada aqui.
cycle_id = simbolo:ancora:entry_s (aceite_1_live_demo,
linha do cycle_id). Associacao: o evento 'votes' casa com o evento cycle_id imediatamente
anterior ainda livre se pid, run_id, symbol, ts_epoch (e candle_ancora_utc,
quando ambos tem) forem iguais; senao RECUSADO_AMBIGUO_*. Um cycle_id casa
com UM votes; duplicado nao conta como voto novo. entry_s vem do proprio
cycle_id (simbolo:ancora:entry_s). Sem rede.
"""
from __future__ import annotations

import csv
import json
import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.agents import directional_selection as ds  # noqa: E402
from engine.agents.directional_contract import (  # noqa: E402
    ABSENCE, AGENT_IDS)

ESCOPO = dict(broker='deriv', asset_class='forex', product='options',
              contract_family='rise_fall', environment='demo',
              symbol='frxEURUSD', duration_s=900, decision_id='d1',
              signal_id='s1', horizon_id='h1', evidence_asof_ms=1000,
              weight_version='w1', config_version='c1',
              memory_version='m1')
PESOS = tuple((a, '1') for a in AGENT_IDS)
DIRECAO = ('favor', 'contra', 'analyst_technical', 'analyst_news',
           'timemachine', 'synthesis', 'multiround_debate', 'risk_debate')
COLUNAS = ('arquivo', 'linha', 'ts', 'A', 'call', 'put', 'ausentes',
           'resultado_legado', 'resultado_5de8', 'lado_5de8')


def _conf_ok(v):
    return type(v) in (int, float) and not isinstance(v, bool) \
        and 0 <= v <= 1 and round(v * 1000000) / 1000000 == v


def _lado(v):
    """Lado do voto: 'action' (formato real dos cycle-logs), com
    'direction' como fallback quando 'action' nao existe."""
    if type(v) is not dict:
        return None
    return v['action'] if 'action' in v else v.get('direction')


def registros(votes):
    """votes (dict papel -> dict) -> registros do seletor."""
    out = {}
    for a in AGENT_IDS:
        v = votes.get(a) if type(votes) is dict else None
        lado = _lado(v)
        ok = (type(v) is dict and v.get('status') == 'available'
              and lado in ('CALL', 'PUT')
              and _conf_ok(v.get('confidence')))
        if ok:
            out[a] = dict(scope=dict(ESCOPO), status='available',
                          action=lado,
                          confidence=v['confidence'],
                          reason_code=lado.lower())
        else:
            rc = v.get('reason_code') if type(v) is dict else None
            rc = rc if rc in ABSENCE else 'missing'
            out[a] = dict(scope=dict(ESCOPO), status='unavailable',
                          action=None, confidence=None, reason_code=rc)
    return out


def seleciona(recs, regra_5de8):
    antigo = os.environ.get('ODT_QUORUM_5DE8')
    if regra_5de8:
        os.environ['ODT_QUORUM_5DE8'] = '1'
    else:
        os.environ.pop('ODT_QUORUM_5DE8', None)
    try:
        return ds.select(
            recs, trusted_scope=dict(ESCOPO),
            eligible_symbols=frozenset(('frxEURUSD',)),
            received_mono={a: 100 for a in recs}, now_mono=100,
            policy_weights=PESOS, weight_version='w1',
            config_version='c1', memory_version='m1',
            profile='forex_v1', trusted_stake=1)
    except (ds.SelectionError, ValueError) as exc:
        return type('Falha', (), {'result': 'ERRO_' + type(exc).__name__})()
    finally:
        if antigo is None:
            os.environ.pop('ODT_QUORUM_5DE8', None)
        else:
            os.environ['ODT_QUORUM_5DE8'] = antigo


def linha_csv(nome, n, ts, votes):
    recs = registros(votes)
    dis = [a for a in DIRECAO if recs[a]['status'] == 'available']
    call = sum(1 for a in dis if recs[a]['action'] == 'CALL')
    put = len(dis) - call
    leg = seleciona(recs, False).result
    novo = seleciona(recs, True).result
    return (nome, n, ts, len(dis), call, put, len(DIRECAO) - len(dis),
            leg, novo, novo if novo in ('CALL', 'PUT') else '')


RODAPE = ('# CONTRAFACTUAL (op_* = oportunidades independentes por '
          'simbolo+entry_s; EMPATE conta como errou so se entrou). ')
RODAPE0 = ('# CONTRAFACTUAL. Amostra minuscula (poucos ciclos, um par): nao '
          'prova nada estatisticamente; serve so como sanidade da logica. '
          'Vela aproximada por velas de 60 s (hipotese).')
DURACAO_S = 900


def _vela(con, simbolo, entry_s):
    """CALL/PUT/EMPATE ou SEM_VELA (so leitura). Valores forcados a float;
    texto nao numerico ou nao finito = SEM_VELA (nunca compara string)."""
    def pega(ep):
        r = con.execute('SELECT open FROM candles WHERE symbol=? AND '
                        'granularity_s=60 AND epoch=?',
                        (simbolo, ep)).fetchone()
        if r is None:
            return None
        try:
            v = float(r[0])
        except (TypeError, ValueError):
            return None
        return v if v == v and v not in (float('inf'), float('-inf')) \
            and v > 0 else None
    ent = pega(entry_s)
    sai = pega(entry_s + DURACAO_S)
    if ent is None or sai is None:
        return 'SEM_VELA'
    return 'CALL' if sai > ent else 'PUT' if sai < ent else 'EMPATE'


def _cycle(d):
    cid = d.get('cycle_id')
    if type(cid) is not str:
        return None
    p = cid.split(':')
    if len(p) != 3 or not p[1].isdigit() or not p[2].isdigit():
        return None
    return p[0], int(p[1]), int(p[2])


def _casa(cyc, vot):
    """None se o votes casa SEM ambiguidade com o evento cycle_id
    imediatamente anterior e ainda livre; senao codigo do motivo."""
    if cyc is None:
        return 'AMBIGUO_SEM_CYCLE_ANTERIOR'
    for k in ('pid', 'run_id', 'symbol', 'ts_epoch'):
        if k not in cyc or k not in vot or cyc[k] != vot[k]:
            return 'AMBIGUO_DIVERGE_' + k.upper()
    if 'candle_ancora_utc' in cyc and 'candle_ancora_utc' in vot \
            and cyc['candle_ancora_utc'] != vot['candle_ancora_utc']:
        return 'AMBIGUO_DIVERGE_ANCORA'
    return None


def modo_par(pares, saida):
    w = csv.writer(saida, lineterminator='\n')
    w.writerow(('arquivo', 'linha', 'cycle_id', 'A', 'regra_7de8',
                'regra_5de8', 'vela', 'acertou_5de8'))
    vistos = set()
    resumo = dict(ciclos=0, recusados=0, duplicatas=0, entraria_5=0,
                  acertou=0, errou=0, sem_vela=0, linhas_sem_vela=0,
                  oportunidades=0, op_entraria_5=0, op_acertou=0,
                  op_errou=0, op_sem_vela=0)
    ops = {}   # (simbolo, entry_s) -> lado 5de8 / vela da 1a ocorrencia
    for log, db in pares:
        con = sqlite3.connect('file:%s?mode=ro' % Path(db).as_posix(),
                              uri=True)
        try:
            with open(log, encoding='utf-8') as fh:
                ult = None       # ultimo evento cycle_id (dict) ainda livre
                for n, txt in enumerate(fh, 1):
                    try:
                        d = json.loads(txt)
                    except ValueError:
                        continue
                    if type(d) is not dict:
                        continue
                    if type(d.get('votes')) is not dict:
                        if _cycle(d) is not None:
                            ult = d
                        continue
                    motivo = _casa(ult, d)
                    cyc, ult = ult, None   # qualquer votes consome o anterior
                    if motivo:
                        resumo['recusados'] += 1
                        w.writerow((Path(log).name, n, 'RECUSADO_' + motivo,
                                    '', '', '', '', ''))
                        continue
                    cy = _cycle(cyc)
                    chave = (Path(log).name,) + cy
                    if chave in vistos:
                        resumo['duplicatas'] += 1
                        continue
                    vistos.add(chave)
                    r = linha_csv(Path(log).name, n, '', d['votes'])
                    vela = _vela(con, cy[0], cy[2])
                    lado = r[9]
                    ac = ''
                    if vela == 'SEM_VELA':
                        resumo['linhas_sem_vela'] += 1
                    op = (cy[0], cy[2])
                    if op not in ops:
                        ops[op] = (lado, vela)
                    if lado:
                        resumo['entraria_5'] += 1
                        if vela == 'SEM_VELA':
                            resumo['sem_vela'] += 1
                        elif vela == lado:
                            ac, resumo['acertou'] = 'sim', resumo['acertou'] + 1
                        else:
                            ac, resumo['errou'] = 'nao', resumo['errou'] + 1
                    resumo['ciclos'] += 1
                    w.writerow((Path(log).name, n, ':'.join(map(str, cy)),
                                r[3], r[7], r[8], vela, ac))
        finally:
            con.close()
    resumo['oportunidades'] = len(ops)
    for lado_o, vela_o in ops.values():
        if lado_o:
            resumo['op_entraria_5'] += 1
            if vela_o == 'SEM_VELA':
                resumo['op_sem_vela'] += 1
            elif vela_o == lado_o:
                resumo['op_acertou'] += 1
            else:
                resumo['op_errou'] += 1
    saida.write('# resumo: ' + ' '.join('%s=%s' % kv for kv in resumo.items())
                + '\n')
    saida.write(RODAPE + RODAPE0[len('# CONTRAFACTUAL.'):] + '\n')
    return 0


def main(argv=None, saida=sys.stdout):
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        raise SystemExit('uso: contrafactual_quorum.py CYCLE_LOG...')
    if args[0] == '--par':
        pares = []
        while args:
            if args[0] != '--par' or len(args) < 3:
                raise SystemExit('uso: --par CYCLE_LOG RUN_SQLITE')
            pares.append((args[1], args[2]))
            args = args[3:]
        return modo_par(pares, saida)
    w = csv.writer(saida, lineterminator='\n')
    w.writerow(COLUNAS)
    for caminho in args:
        nome = Path(caminho).name
        with open(caminho, encoding='utf-8') as fh:
            for n, txt in enumerate(fh, 1):
                try:
                    d = json.loads(txt)
                except ValueError:
                    continue
                if type(d) is not dict or type(d.get('votes')) is not dict:
                    continue
                w.writerow(linha_csv(nome, n, d.get('ts', ''), d['votes']))
    return 0


if __name__ == '__main__':
    sys.exit(main())
