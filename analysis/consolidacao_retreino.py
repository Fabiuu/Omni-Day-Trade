"""Consolidacao do retreino cronologico por bucket mensal (item 26).

Le (SO leitura) o relatorio versionado de `analysis/retreino_cronologico`
e expoe o que o .md dele nao mostra: o total do BLOCO mensal (ops novas
do mes, nao acumuladas) e o por par x por mes, legiveis. Nada e
re-rodado: nenhum backtest, nenhum peso vai para o motor, nenhum
default e tocado.

    python3 -m analysis.consolidacao_retreino \
        --relatorio analysis/relatorio-retreino-cronologico-20261210.json \
        --saida saida/item26

Escreve `relatorio.json` + `relatorio.md` em `--saida`. Saida 0 = ok,
1 = erro de dados, 2 = argumentos invalidos.

REGRAS (documentadas, nao inventadas):
- `por_janela`: por versao mensal, o total do BLOCO, extraido de
  `versoes[].bloco.total` SEM recomputar acerto/IC/breakeven/conclusao.
  O numero mensal e lido, nunca alterado. Bucket vazio (n=0) sai como
  conclusao `sem_amostra`, com n=0 exibido, nunca escondido.
- `amostra_insuficiente`: n < MIN_OPS_BLOCO (30), mesma regra de
  `analysis.acerto_breakeven.AMOSTRA_MINIMA`. O numero continua exibido.
  A flag registrada no bloco e extraida verbatim; se discordar de n<30,
  a divergencia vai para a checagem de consistencia, nunca e escondida.
- `por_par`: por par agregado em todas as janelas — soma EXATA de n e
  wins; acerto = wins/n; IC de Wilson a 95% a partir de (wins, n)
  (REUSADO de `engine.storage.medidor_estatistica.wilson`); breakeven
  agregado = N / soma(n_mes / be_mes) sobre os meses com n>0 e be
  valido, ou seja, 1 / payout medio ponderado por n — recuperado dos
  breakevens mensais, sem inventar payout.
- `conclusao` do agregado: 'acima'/'abaixo' so com o IC inteiro de um
  lado do breakeven; 'inconclusivo' se cruzar; 'sem_amostra' se n=0;
  'sem_breakeven' se nenhum mes tiver breakeven valido.
- `total_consolidado`: soma dos blocos (n, wins, acerto, Wilson,
  breakeven pela mesma formula, conclusao). A checagem de consistencia
  compara com `total_final` do relatorio; qualquer divergencia e
  reportada em `consistencia.divergencias`, nunca escondida.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

from engine.storage.medidor_estatistica import wilson as wilson_motor

MIN_OPS_BLOCO = 30


def _eh_numero(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) \
        and math.isfinite(x)


def _int_nao_negativo(x, campo: str) -> int:
    if isinstance(x, bool) or not isinstance(x, int) or x < 0:
        raise ValueError('campo_invalido: %s' % campo)
    return x


def _numero_ou_nulo(x, campo: str):
    if x is None:
        return None
    if not _eh_numero(x):
        raise ValueError('campo_invalido: %s' % campo)
    return x


def _valida_relatorio(rel) -> None:
    """Valida a estrutura do relatorio. Falha fechado em dado invalido."""
    if not isinstance(rel, dict):
        raise ValueError('relatorio_invalido: raiz nao e objeto')
    versoes = rel.get('versoes')
    if not isinstance(versoes, list) or not versoes:
        raise ValueError('relatorio_invalido: versoes ausente ou vazio')
    total_final = rel.get('total_final')
    if not isinstance(total_final, dict):
        raise ValueError('relatorio_invalido: total_final ausente')
    _int_nao_negativo(total_final.get('n'), 'total_final.n')
    _int_nao_negativo(total_final.get('wins'), 'total_final.wins')
    if total_final['wins'] > total_final['n']:
        raise ValueError('relatorio_invalido: total_final wins > n')
    for v in versoes:
        if not isinstance(v, dict):
            raise ValueError('relatorio_invalido: versao nao e objeto')
        bloco = v.get('bloco')
        if not isinstance(bloco, dict):
            raise ValueError('relatorio_invalido: versao sem bloco')
        total = bloco.get('total')
        if not isinstance(total, dict):
            raise ValueError('relatorio_invalido: bloco sem total')
        _extrai_total(total)
        por_par = bloco.get('por_par')
        if not isinstance(por_par, dict):
            raise ValueError('relatorio_invalido: bloco sem por_par')
        for par, t in por_par.items():
            if not isinstance(t, dict):
                raise ValueError('relatorio_invalido: por_par nao e objeto')
            _extrai_total(t)


def carrega_relatorio(caminho) -> dict:
    """Le o JSON do retreino cronologico. Falha fechado em dado invalido."""
    try:
        rel = json.loads(Path(caminho).read_text(encoding='utf-8'))
    except (OSError, ValueError) as e:
        raise ValueError('relatorio_invalido: %s' % e) from e
    _valida_relatorio(rel)
    return rel


def _extrai_total(total: dict) -> dict:
    """Extrai um total de bloco verbatim; n=0 vira sem_amostra.

    Acerto/IC/breakeven/conclusao sao lidos, nunca recomputados. A flag
    registrada e lida verbatim; a checagem de consistencia confere se
    ela concorda com n < MIN_OPS_BLOCO.
    """
    n = _int_nao_negativo(total.get('n'), 'n')
    wins = _int_nao_negativo(total.get('wins'), 'wins')
    if wins > n:
        raise ValueError('relatorio_invalido: wins > n')
    be = _numero_ou_nulo(total.get('breakeven'), 'breakeven')
    if be is not None and be <= 0:
        raise ValueError('relatorio_invalido: breakeven <= 0')
    flag = total.get('amostra_insuficiente')
    if flag is None:
        flag = n < MIN_OPS_BLOCO
    if not isinstance(flag, bool):
        raise ValueError('relatorio_invalido: amostra_insuficiente')
    if n == 0:
        return {'n': 0, 'wins': 0, 'acerto': None, 'breakeven': be,
                'ic_inf': None, 'ic_sup': None, 'conclusao': 'sem_amostra',
                'amostra_insuficiente': True}
    return {'n': n, 'wins': wins,
            'acerto': _numero_ou_nulo(total.get('acerto'), 'acerto'),
            'breakeven': be,
            'ic_inf': _numero_ou_nulo(total.get('ic_inf'), 'ic_inf'),
            'ic_sup': _numero_ou_nulo(total.get('ic_sup'), 'ic_sup'),
            'conclusao': total.get('conclusao'),
            'amostra_insuficiente': flag}


def _conclusao(ic_inf, ic_sup, breakeven) -> str:
    if ic_inf is None or ic_sup is None:
        return 'sem_amostra'
    if breakeven is None:
        return 'sem_breakeven'
    if ic_inf > breakeven:
        return 'acima'
    if ic_sup < breakeven:
        return 'abaixo'
    return 'inconclusivo'


def por_janela(rel: dict) -> list:
    """Por versao mensal, o total do BLOCO (ops novas do mes)."""
    out = []
    for v in rel['versoes']:
        t = _extrai_total(v['bloco']['total'])
        out.append({'versao': v.get('versao'), 'rotulo': v.get('rotulo'),
                    'inicio': v['bloco'].get('inicio', v.get('inicio')),
                    'fim': v['bloco'].get('fim', v.get('fim')),
                    'parcial': bool(v.get('parcial')), **t})
    return out


def por_janela_por_par(rel: dict) -> list:
    """Por versao x par, o bloco daquele par naquele mes."""
    out = []
    for v in rel['versoes']:
        for par in sorted(v['bloco']['por_par']):
            t = _extrai_total(v['bloco']['por_par'][par])
            out.append({'versao': v.get('versao'),
                        'rotulo': v.get('rotulo'), 'par': par, **t})
    return out


def _agrega(n_wins_be) -> dict:
    """Agrega (n, wins, breakeven) de varios meses.

    n_wins_be: lista de (n, wins, breakeven). Soma exata de n/wins;
    breakeven = N / soma(n/be) sobre os meses com n>0 e be valido.
    """
    n = sum(x[0] for x in n_wins_be)
    wins = sum(x[1] for x in n_wins_be)
    den = sum(x[0] / x[2] for x in n_wins_be
              if x[0] > 0 and x[2] is not None and x[2] > 0)
    be = (n / den) if (n > 0 and den > 0) else None
    if n == 0:
        return {'n': 0, 'wins': 0, 'acerto': None, 'breakeven': None,
                'ic_inf': None, 'ic_sup': None, 'conclusao': 'sem_amostra',
                'amostra_insuficiente': True}
    ic_inf, ic_sup = wilson_motor(wins, n)
    return {'n': n, 'wins': wins, 'acerto': wins / n, 'breakeven': be,
            'ic_inf': ic_inf, 'ic_sup': ic_sup,
            'conclusao': _conclusao(ic_inf, ic_sup, be),
            'amostra_insuficiente': n < MIN_OPS_BLOCO}


def por_par(rel: dict) -> list:
    """Por par agregado em todas as janelas (soma exata de n/wins)."""
    pares = {}
    for v in rel['versoes']:
        for par, t in v['bloco']['por_par'].items():
            ext = _extrai_total(t)
            pares.setdefault(par, []).append(
                (ext['n'], ext['wins'], ext['breakeven']))
    return [{'par': par, **_agrega(meses)}
            for par, meses in sorted(pares.items())]


def total_consolidado(janelas: list) -> dict:
    """Soma dos blocos (n, wins, acerto, Wilson, breakeven, conclusao)."""
    return _agrega([(j['n'], j['wins'], j['breakeven']) for j in janelas])


def consistencia(rel: dict, janelas: list, janelas_par: list,
                 consolidado: dict) -> dict:
    """Compara a soma dos blocos com total_final; divergencia e exposta.

    Confere: soma dos n/wins dos blocos vs total_final; flag
    amostra_insuficiente registrada vs regra n < MIN_OPS_BLOCO em cada
    entrada extraida; soma por par vs total consolidado.
    """
    divs = []
    tf = rel['total_final']
    soma_n = sum(j['n'] for j in janelas)
    soma_w = sum(j['wins'] for j in janelas)
    if soma_n != tf['n']:
        divs.append('soma_blocos_n=%d != total_final_n=%d'
                    % (soma_n, tf['n']))
    if soma_w != tf['wins']:
        divs.append('soma_blocos_wins=%d != total_final_wins=%d'
                    % (soma_w, tf['wins']))
    if consolidado['n'] != tf['n'] or consolidado['wins'] != tf['wins']:
        divs.append('total_consolidado diverge de total_final')
    for entrada in list(janelas) + list(janelas_par):
        esperado = entrada['n'] < MIN_OPS_BLOCO
        if entrada['amostra_insuficiente'] != esperado:
            divs.append('flag amostra_insuficiente diverge em %s %s: '
                        'registrada=%s, regra n<30=%s'
                        % (entrada.get('versao'), entrada.get('par', ''),
                           entrada['amostra_insuficiente'], esperado))
    soma_par_n = sum(p['n'] for p in por_par(rel))
    if soma_par_n != soma_n:
        divs.append('soma_por_par_n=%d != soma_blocos_n=%d'
                    % (soma_par_n, soma_n))
    excl = rel.get('ops_excluidas_limite') or {}
    return {'ok': not divs, 'divergencias': divs,
            'soma_blocos_n': soma_n, 'soma_blocos_wins': soma_w,
            'total_final_n': tf['n'], 'total_final_wins': tf['wins'],
            'ops_excluidas_limite_n': excl.get('n'),
            'ops_excluidas_limite_wins': excl.get('wins')}


def relatorio(rel: dict) -> dict:
    """Consolida o relatorio versionado por bucket mensal."""
    _valida_relatorio(rel)
    janelas = por_janela(rel)
    janelas_par = por_janela_por_par(rel)
    pares = por_par(rel)
    consolidado = total_consolidado(janelas)
    cons = consistencia(rel, janelas, janelas_par, consolidado)
    return {'fonte': rel.get('fonte'), 'janela': rel.get('janela'),
            'payout': rel.get('payout'),
            'payout_convencao': rel.get('payout_convencao'),
            'schema_version': rel.get('schema_version'),
            'por_janela': janelas,
            'por_janela_por_par': janelas_par,
            'por_par': pares,
            'total_consolidado': consolidado,
            'total_final_registrado': {
                'n': rel['total_final']['n'],
                'wins': rel['total_final']['wins'],
                'acerto': rel['total_final'].get('acerto'),
                'breakeven': rel['total_final'].get('breakeven'),
                'ic_inf': rel['total_final'].get('ic_inf'),
                'ic_sup': rel['total_final'].get('ic_sup'),
                'conclusao': rel['total_final'].get('conclusao')},
            'consistencia': cons}


def _fmt(x, casas=4):
    return ('%.{}f'.format(casas) % x) if isinstance(x, float) else str(x)


def _fmt_ic(inf, sup):
    if inf is None or sup is None:
        return '-'
    return '[%s, %s]' % (_fmt(inf), _fmt(sup))


def _md(rel: dict) -> str:
    l = ['# Consolidacao do retreino cronologico por bucket mensal '
         '(item 26)', '']
    jan = rel.get('janela') or {}
    l.append('janela: %s a %s' % (jan.get('primeiro'), jan.get('ultimo')))
    l.append('payout %s %s' % (rel.get('payout_convencao'),
                               rel.get('payout')))
    l.append('')
    l.append('## Por janela mensal (bloco: ops novas do mes, nao '
             'acumuladas)')
    l.append('')
    l.append('| versao | rotulo | n | wins | acerto | breakeven | '
             'IC 95% Wilson | conclusao | amostra_insuficiente |')
    l.append('|---|---|---:|---:|---:|---:|---|---:|---:|')
    for j in rel['por_janela']:
        l.append('| %s%s | %s | %d | %d | %s | %s | %s | %s | %s |'
                 % (j['versao'], ' parcial' if j['parcial'] else '',
                    j['rotulo'], j['n'], j['wins'], _fmt(j['acerto']),
                    _fmt(j['breakeven']), _fmt_ic(j['ic_inf'], j['ic_sup']),
                    j['conclusao'],
                    'sim' if j['amostra_insuficiente'] else 'nao'))
    l.append('')
    l.append('## Por par (agregado em todas as janelas)')
    l.append('')
    l.append('| par | n | wins | acerto | breakeven | IC 95% Wilson | '
             'conclusao | amostra_insuficiente |')
    l.append('|---|---:|---:|---:|---:|---|---:|---:|')
    for p in rel['por_par']:
        l.append('| %s | %d | %d | %s | %s | %s | %s | %s |'
                 % (p['par'], p['n'], p['wins'], _fmt(p['acerto']),
                    _fmt(p['breakeven']), _fmt_ic(p['ic_inf'], p['ic_sup']),
                    p['conclusao'],
                    'sim' if p['amostra_insuficiente'] else 'nao'))
    l.append('')
    l.append('## Por janela x por par (bloco)')
    l.append('')
    l.append('| versao | par | n | wins | acerto | breakeven | '
             'conclusao | amostra_insuficiente |')
    l.append('|---|---|---:|---:|---:|---:|---:|---:|')
    for e in rel['por_janela_por_par']:
        l.append('| %s | %s | %d | %d | %s | %s | %s | %s |'
                 % (e['versao'], e['par'], e['n'], e['wins'],
                    _fmt(e['acerto']), _fmt(e['breakeven']), e['conclusao'],
                    'sim' if e['amostra_insuficiente'] else 'nao'))
    l.append('')
    c = rel['consistencia']
    tc = rel['total_consolidado']
    l.append('## Total consolidado (soma dos blocos)')
    l.append('')
    l.append('n=%d, wins=%d, acerto=%s, breakeven=%s, IC 95%% Wilson=%s, '
             'conclusao=%s, amostra_insuficiente=%s'
             % (tc['n'], tc['wins'], _fmt(tc['acerto']),
                _fmt(tc['breakeven']), _fmt_ic(tc['ic_inf'], tc['ic_sup']),
                tc['conclusao'],
                'sim' if tc['amostra_insuficiente'] else 'nao'))
    l.append('')
    l.append('## Consistencia (soma dos blocos vs total_final)')
    l.append('')
    l.append('ok=%s; soma_blocos n=%d wins=%d; total_final n=%d wins=%d; '
             'ops excluidas no limite n=%s wins=%s'
             % ('sim' if c['ok'] else 'NAO',
                c['soma_blocos_n'], c['soma_blocos_wins'],
                c['total_final_n'], c['total_final_wins'],
                c['ops_excluidas_limite_n'],
                c['ops_excluidas_limite_wins']))
    if c['divergencias']:
        l.append('')
        for d in c['divergencias']:
            l.append('- DIVERGENCIA: %s' % d)
    l.append('')
    l.append('Breakeven agregado = N / soma(n_mes / be_mes), ou seja, '
             '1 / payout medio ponderado por n; recuperado dos '
             'breakevens mensais, sem inventar payout. Amostra '
             'insuficiente: n < 30; o numero continua exibido.')
    return '\n'.join(l) + '\n'


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--relatorio', required=True,
                    help='JSON do retreino cronologico')
    ap.add_argument('--saida', required=True, help='diretorio de saida')
    args = ap.parse_args(argv)
    try:
        rel = carrega_relatorio(args.relatorio)
    except ValueError as e:
        print('erro: %s' % e, file=sys.stderr)
        return 1
    out = relatorio(rel)
    saida = Path(args.saida)
    saida.mkdir(parents=True, exist_ok=True)
    (saida / 'relatorio.json').write_text(
        json.dumps(out, indent=2, sort_keys=True, ensure_ascii=False)
        + '\n', encoding='utf-8')
    (saida / 'relatorio.md').write_text(_md(out), encoding='utf-8')
    if not out['consistencia']['ok']:
        for d in out['consistencia']['divergencias']:
            print('divergencia: %s' % d, file=sys.stderr)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
