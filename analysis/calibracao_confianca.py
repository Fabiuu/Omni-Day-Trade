"""Relatorio de calibracao da confianca (item 12).

Confianca prevista vs acerto real, por faixa de confianca e por
agente, com n e intervalo de Wilson. Analise pura, so leitura: le o
journal SQLite do motor (read-only, nunca escreve).

    python3 -m analysis.calibracao_confianca --journal <journal.db> --saida <dir>

Escreve `relatorio.json` + `relatorio.md` em `--saida`. Saida 0 = ok,
1 = erro de dados, 2 = argumentos invalidos.

Reuso (nunca duplicado):
- engine/data/confidence_calibration.mapa_isotonic (mapa isotonico)
- engine/data/calibracao_estabilidade.valida_calibracao (veredito de
  estabilidade: split-half + medidor)
- engine/reporting_desempenho.calibracao (confianca prevista vs acerto
  real por faixa)
- engine/storage/medidor_estatistica.wilson (IC de Wilson 95%)

Confianca da decisao = media das confiancas dos votos approve=1 do
sinal (a mesma do motor); sem voto approve, a op fica sem confianca
e sai da calibracao por decisao (contada em ignoradas). Por agente,
cada voto (approve 0 ou 1) e uma observacao (confianca do agente,
resultado liquidado da decisao). Por faixa, n < 30 marca
amostra_insuficiente_faixa (a faixa continua exibida com n,
ECE/Brier, sem esconder); o minimo por faixa (30) nao muda os
limites globais (mapa/veredito 100, split-half 200). Mapa
isotonico e veredito exigem n >= 100 (split-half exige 200); abaixo
disso saem None e o relatorio marca amostra_insuficiente (nunca
inventa).

ECE e Brier por faixa: ECE da faixa = |confianca media prevista -
taxa real de acerto| ponderado pela fracao de amostras da faixa
(soma = ECE global); Brier da faixa = media de (p - y)^2 na faixa
(media sobre todas as ops = Brier global). Aviso de amostra minima
distingue os dois limiares (mapa/veredito: 100; split-half: 200).

Deterministico: mesma entrada => mesma saida (chaves ordenadas, sem
relogio no relatorio).
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

from analysis import journal_leitura as jl
from engine.agents.directional_contract import AGENT_IDS
from engine.data.calibracao_estabilidade import (
    MIN_OPS_SPLIT, valida_calibracao)
from engine.data.confidence_calibration import MIN_OPS, mapa_isotonic
from engine.reporting_desempenho import calibracao as calibracao_motor
from engine.storage.medidor_estatistica import wilson as wilson_motor

FAIXAS = ((0.0, 0.5), (0.5, 0.6), (0.6, 0.7), (0.7, 0.8), (0.8, 1.01))

# Minimo por faixa para ler ECE/Brier da faixa: n >= 30. Faixa com
# n < 30 sai marcada amostra_insuficiente_faixa, mas continua
# exibida (n, ECE/Brier). Nao mexe nos limites globais: mapa/
# veredito exigem MIN_OPS (100), split-half exige MIN_OPS_SPLIT
# (200), definidos no motor.
MIN_OPS_FAIXA = 30


def carrega_ops(conn):
    """Ops de calibracao do journal. Retorna (ops_decisao, ops_agente,
    ignoradas): ops_decisao = [{'confidence','result','symbol',
    'decided_at'}]; ops_agente = [{'agent','confidence','result'}];
    ignoradas = n de liquidadas sem confianca de decisao."""
    decisoes = {d['decision_id']: d for d in jl.le_decisoes(conn)}
    votos = jl.le_votos(conn)
    liquidadas = jl.le_decisoes_liquidadas(conn)
    votos_por_sinal = {}
    for v in votos:
        votos_por_sinal.setdefault(v['signal_id'], []).append(v)
    ops_decisao = []
    ops_agente = []
    ignoradas = 0
    for liq in liquidadas:
        d = decisoes.get(liq['decision_id'])
        if d is None:
            ignoradas += 1
            continue
        vs = votos_por_sinal.get(d['signal_id'], [])
        # por agente: cada voto e uma observacao
        for v in vs:
            try:
                c = float(v.get('confidence'))
            except (TypeError, ValueError):
                continue
            if not math.isfinite(c) or not (0.0 <= c <= 1.0):
                continue
            ops_agente.append({'agent': v['agent_name'], 'confidence': c,
                               'result': liq['result'],
                               'symbol': liq['symbol']})
        # por decisao: media dos votos approve=1
        confs = []
        for v in vs:
            if v.get('approve') != 1:
                continue
            try:
                c = float(v.get('confidence'))
            except (TypeError, ValueError):
                continue
            if math.isfinite(c) and 0.0 <= c <= 1.0:
                confs.append(c)
        if not confs:
            ignoradas += 1
            continue
        ops_decisao.append({
            'confidence': sum(confs) / len(confs),
            'result': liq['result'], 'symbol': liq['symbol'],
            'decided_at': liq['decided_at']})
    return ops_decisao, ops_agente, ignoradas


def _ops_validas(ops):
    """Ops com confianca numerica finita em [0,1] e resultado win/loss."""
    out = []
    for o in ops:
        c = o.get('confidence')
        if (type(c) not in (int, float) or isinstance(c, bool)
                or not math.isfinite(c) or not (0.0 <= c <= 1.0)):
            continue
        if o.get('result') not in ('win', 'loss'):
            continue
        out.append(o)
    return out


def _ece_brier_por_faixa(ops):
    """ECE e Brier por faixa. ece = |conf_media - acerto| *
    (n_faixa / n_total); brier = media de (p - y)^2 na faixa.
    Retorna (por_faixa, ece_global, brier_global): faixa vazia tem
    None nos dois; sem ops, os globais sao None."""
    validas = _ops_validas(ops)
    n_total = len(validas)
    out = []
    ece_global = 0.0
    brier_soma = 0.0
    for lo, hi in FAIXAS:
        g = [o for o in validas if lo <= o['confidence'] < hi]
        if not g:
            out.append({'faixa': [lo, min(hi, 1.0)], 'n': 0,
                        'ece': None, 'brier': None})
            continue
        conf_media = sum(o['confidence'] for o in g) / len(g)
        acerto = sum(1 for o in g if o['result'] == 'win') / len(g)
        ece = abs(conf_media - acerto) * (len(g) / n_total)
        brier = sum(
            (o['confidence']
             - (1.0 if o['result'] == 'win' else 0.0)) ** 2
            for o in g) / len(g)
        out.append({'faixa': [lo, min(hi, 1.0)], 'n': len(g),
                    'ece': ece, 'brier': brier})
        ece_global += ece
        brier_soma += brier * len(g)
    return out, (ece_global if n_total else None), (
        brier_soma / n_total if n_total else None)


def _avisos_amostra(n):
    """Avisos de amostra minima, um por limiar: mapa/veredito exige
    n >= MIN_OPS (100); comparar as duas metades (split-half) exige
    n >= MIN_OPS_SPLIT (200). Lista vazia quando n cobre os dois."""
    avisos = []
    if n < MIN_OPS:
        avisos.append({
            'codigo': 'amostra_insuficiente_mapa',
            'limite': MIN_OPS, 'n': n,
            'mensagem': 'amostra insuficiente para o mapa isotonico e '
            'o veredito de estabilidade (n=%d < %d): mapa/veredicto '
            'nao emitidos; a calibracao nao pode ser lida com N '
            'pequeno' % (n, MIN_OPS)})
    if n < MIN_OPS_SPLIT:
        avisos.append({
            'codigo': 'amostra_insuficiente_split_half',
            'limite': MIN_OPS_SPLIT, 'n': n,
            'mensagem': 'amostra insuficiente para comparar as duas '
            'metades (split-half) (n=%d < %d): a estabilidade entre '
            'metades nao pode ser lida com N pequeno'
            % (n, MIN_OPS_SPLIT)})
    return avisos


def _faixas_com_wilson(ops):
    """Por faixa: n, confianca media, acerto e IC de Wilson. Usa o
    medidor do motor (reporting_desempenho.calibracao) e acrescenta
    o Wilson (wins = round(acerto*n), exato pois acerto = h/n) e o
    ECE/Brier da faixa."""
    base = calibracao_motor(ops)
    ece_brier, _, _ = _ece_brier_por_faixa(ops)
    out = []
    for faixa, eb in zip(base, ece_brier):
        n = faixa['n']
        acerto = faixa['acerto']
        if n and acerto is not None:
            wins = int(round(acerto * n))
            lo, hi = wilson_motor(wins, n)
        else:
            wins, lo, hi = 0, None, None
        out.append({'faixa': [faixa['faixa'][0], faixa['faixa'][1]],
                    'n': n, 'wins': wins,
                    'conf_media': faixa['conf_media'],
                    'acerto': acerto, 'ic_inf': lo, 'ic_sup': hi,
                    'ece': eb['ece'], 'brier': eb['brier'],
                    'amostra_insuficiente_faixa': n < MIN_OPS_FAIXA})
    return out


def _por_agente(ops_agente):
    por_agente = {}
    for o in ops_agente:
        por_agente.setdefault(o['agent'], []).append(o)
    out = {}
    for agent in sorted(por_agente):
        g = por_agente[agent]
        wins = sum(1 for o in g if o['result'] == 'win')
        lo, hi = wilson_motor(wins, len(g))
        confs = [o['confidence'] for o in g]
        out[agent] = {
            'n': len(g), 'wins': wins,
            'acerto': (wins / len(g)) if g else None,
            'ic_inf': lo, 'ic_sup': hi,
            'conf_media': (sum(confs) / len(confs)) if confs else None,
            'por_faixa': _faixas_com_wilson(
                [{'confidence': o['confidence'], 'result': o['result']}
                 for o in g]),
        }
    return out


def relatorio_calibracao(ops_decisao, ops_agente, ignoradas):
    """Relatorio a partir das ops carregadas (puro, testavel)."""
    n = len(ops_decisao)
    mapa = mapa_isotonic(ops_decisao)
    veredito = valida_calibracao(ops_decisao)
    por_agente = _por_agente(ops_agente)
    _, ece_global, brier_global = _ece_brier_por_faixa(ops_decisao)
    return {
        'item': 12,
        'n_decisoes': n,
        'ignoradas_sem_confianca': ignoradas,
        'amostra_insuficiente': n < MIN_OPS,
        'split_half_insuficiente': n < MIN_OPS_SPLIT,
        'avisos_amostra': _avisos_amostra(n),
        'ece_global': ece_global,
        'brier_global': brier_global,
        'mapa_isotonico': mapa,
        'estabilidade': veredito,
        'por_faixa': _faixas_com_wilson(ops_decisao),
        'por_agente': por_agente,
        'agentes_sem_dados': [a for a in AGENT_IDS if a not in por_agente],
    }


def _md(rel):
    def fmt(x):
        return 'None' if x is None else ('%.4f' % x if isinstance(x, float)
                                          else str(x))
    linhas = ['# Calibracao da confianca (item 12)', '',
               'Fonte: journal SQLite (somente leitura).',
               '| Medida | Valor |', '| --- | --- |',
               '| decisoes liquidadas com confianca | %d |'
               % rel['n_decisoes'],
               '| ignoradas sem confianca | %d |'
               % rel['ignoradas_sem_confianca'],
               '| amostra insuficiente (<100) | %s |'
               % rel['amostra_insuficiente'],
               '| split-half insuficiente (<200) | %s |'
               % rel['split_half_insuficiente'],
               '| ECE global | %s |' % fmt(rel['ece_global']),
               '| Brier global | %s |' % fmt(rel['brier_global']),
               '| mapa isotonico | %s |'
               % ('presente' if rel['mapa_isotonico'] else 'None'),
               '| estabilidade | %s |' % (rel['estabilidade'] or 'None'),
               '', '## Avisos de amostra minima', '']
    if rel['avisos_amostra']:
        for a in rel['avisos_amostra']:
            linhas.append('- AVISO [%s]: %s' % (a['codigo'], a['mensagem']))
    else:
        linhas.append('Nenhum aviso: n=%d cobre os dois minimos '
                       '(mapa/veredito >= %d, split-half >= %d).'
                       % (rel['n_decisoes'], MIN_OPS, MIN_OPS_SPLIT))
    linhas += ['', '## Por faixa de confianca', '',
               '| faixa | n | conf_media | acerto | IC Wilson | ECE | Brier | amostra |',
               '| --- | --- | --- | --- | --- | --- | --- | --- |']
    for f in rel['por_faixa']:
        linhas.append('| %s-%s | %d | %s | %s | [%s, %s] | %s | %s | %s |'
                     % (fmt(f['faixa'][0]), fmt(f['faixa'][1]), f['n'],
                        fmt(f['conf_media']), fmt(f['acerto']),
                        fmt(f['ic_inf']), fmt(f['ic_sup']),
                        fmt(f['ece']), fmt(f['brier']),
                        'insuficiente' if f['amostra_insuficiente_faixa']
                        else 'ok'))
    linhas += ['', '## Por agente', '',
               '| agente | n | conf_media | acerto | IC Wilson |',
               '| --- | --- | --- | --- | --- |']
    for agent in sorted(rel['por_agente']):
        g = rel['por_agente'][agent]
        linhas.append('| %s | %d | %s | %s | [%s, %s] |'
                     % (agent, g['n'], fmt(g['conf_media']),
                        fmt(g['acerto']), fmt(g['ic_inf']), fmt(g['ic_sup'])))
    return '\n'.join(linhas) + '\n'


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--journal', required=True, help='journal SQLite')
    ap.add_argument('--saida', required=True, help='diretorio de saida')
    args = ap.parse_args(argv)
    try:
        conn = jl.abre_journal(args.journal)
    except ValueError as e:
        print('erro: %s' % e, file=sys.stderr)
        return 1
    try:
        ops_decisao, ops_agente, ignoradas = carrega_ops(conn)
    finally:
        conn.close()
    rel = relatorio_calibracao(ops_decisao, ops_agente, ignoradas)
    saida = Path(args.saida)
    saida.mkdir(parents=True, exist_ok=True)
    (saida / 'relatorio.json').write_text(
        json.dumps(rel, indent=2, sort_keys=True, ensure_ascii=False)
        + '\n', encoding='utf-8')
    (saida / 'relatorio.md').write_text(_md(rel), encoding='utf-8')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
