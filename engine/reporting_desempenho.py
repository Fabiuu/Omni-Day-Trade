"""Relatorio de desempenho (item 5 + 4 itens 15:23). So leitura, so exibicao.

Le os espelhos JSON por operacao (engine.storage.forex_operation_json),
DEMO e REAL juntos, cada operacao com sua conta/proveniencia visivel.
O legado do 989 (arquivado em work/legado) entra marcado como 'legado' e
NUNCA conta para o criterio de 200 operacoes do REAL. Nada aqui trava
compra: sao numeros para o relatorio, o painel e o aviso do tray.
"""
import json
import os
from pathlib import Path

PARES_TOTAL = 25
META_REAL = 200
JANELA = 50
FUSO_BRT_S = -3 * 3600
FAIXAS = ((0.0, 0.5), (0.5, 0.6), (0.6, 0.7), (0.7, 0.8), (0.8, 1.01))


def _le_dir(part, origem):
    out = []
    try:
        nomes = sorted(os.listdir(part))
    except OSError:
        return out
    for nome in nomes:
        if not nome.endswith('.json'):
            continue
        p = Path(part) / nome
        try:
            if p.is_symlink() or p.stat().st_size > 32768:
                continue
            d = json.loads(p.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if type(d) is not dict or type(d.get('decided_at')) is not int:
            continue
        d = dict(d)
        d['origem'] = origem
        out.append(d)
    return out


def carregar_ops(directory, legado_dir=None):
    """Ops DEMO+REAL de <directory>/{DEMO,REAL}; legado opcional de
    <legado_dir> (pasta com os mesmos .json), marcado origem='legado'."""
    ops = []
    for conta in ('DEMO', 'REAL'):
        for d in _le_dir(Path(directory) / conta, conta):
            if d.get('conta') == conta:
                ops.append(d)
    if legado_dir is not None:
        ops.extend(_le_dir(legado_dir, 'legado'))
    ops.sort(key=lambda d: d['decided_at'])
    return ops


def liquidadas(ops):
    return [d for d in ops if d.get('result') in ('win', 'loss')]


def breakeven(ops, payout=None):
    """Break-even de acerto: 1/(1+payout) com payout liquido dado; sem
    payout, estimado do lucro medio das vitorias (W) e perdas (L):
    L/(W+L). Sem vitoria ou sem derrota = None (nao inventa)."""
    if payout is not None:
        return 1.0 / (1.0 + float(payout))
    w = [d['profit'] for d in ops
         if d.get('result') == 'win' and type(d.get('profit')) in (int, float)]
    ls = [-d['profit'] for d in ops
          if d.get('result') == 'loss' and type(d.get('profit')) in (int, float)]
    if not w or not ls:
        return None
    mw, ml = sum(w) / len(w), sum(ls) / len(ls)
    # tolerancia: residuo de ponto flutuante (~1e-16) com W+L~0 nao e
    # sinal; sem margem positiva real = None (nao inventa).
    return ml / (mw + ml) if (mw + ml) > 1e-9 else None


def curva_aprendizado(ops, janela=JANELA, payout=None):
    """Acerto em janela movel das ultimas `janela` liquidadas, com a linha
    de break-even. Um ponto por operacao a partir da janela cheia."""
    liq = liquidadas(ops)
    be = breakeven(liq, payout)
    pontos = []
    for i in range(janela, len(liq) + 1):
        win = liq[i - janela:i]
        h = sum(1 for d in win if d['result'] == 'win')
        pontos.append({'n': i, 'ate': win[-1]['decided_at'],
                       'acerto': h / janela})
    return {'janela': janela, 'breakeven': be, 'pontos': pontos,
            'total': len(liq)}


def calibracao(ops, faixas=FAIXAS):
    """Confianca prevista (media da faixa) contra acerto real, com N."""
    out = []
    liq = [d for d in liquidadas(ops)
           if type(d.get('confidence')) in (int, float)]
    for lo, hi in faixas:
        g = [d for d in liq if lo <= d['confidence'] < hi]
        h = sum(1 for d in g if d['result'] == 'win')
        out.append({'faixa': (lo, min(hi, 1.0)), 'n': len(g),
                    'conf_media': (sum(d['confidence'] for d in g) / len(g)
                                   if g else None),
                    'acerto': (h / len(g) if g else None)})
    return out


def placar_real(ops, versao_final=None, meta=META_REAL, payout=None):
    """X/200 operacoes REAL da versao final (legado fora), lucro sim/nao,
    pares acima do break-even (de 25). versao_final = conjunto de
    code_hash aceitos (None = todos os REAL verificados)."""
    reais = [d for d in liquidadas(ops)
             if d.get('origem') == 'REAL' and d.get('conta') == 'REAL'
             and d.get('provenance') == 'real_verified'
             and (versao_final is None
                  or d.get('code_hash') in versao_final)]
    lucro = sum(d['profit'] for d in reais
                if type(d.get('profit')) in (int, float))
    be = breakeven(reais, payout)
    por_par = {}
    for d in reais:
        por_par.setdefault(d['symbol'], []).append(d)
    acima = 0
    for g in por_par.values():
        if be is not None and sum(1 for d in g
                                  if d['result'] == 'win') / len(g) > be:
            acima += 1
    return {'ops': len(reais), 'meta': meta, 'lucro': lucro,
            'lucro_positivo': lucro > 0, 'breakeven': be,
            'pares_acima': acima, 'pares_total': PARES_TOTAL,
            'pares_com_dados': len(por_par),
            'legado_ignorado': sum(1 for d in ops
                                   if d.get('origem') == 'legado')}


def _dia_brt(ts):
    return int((ts + FUSO_BRT_S) // 86400)


def alerta_queda(ops, janela=JANELA, dias=3, payout=None):
    """Aviso (nunca bloqueia): o acerto da janela movel ao fim de cada um
    dos ultimos `dias` dias consecutivos (BRT) ficou abaixo do break-even.
    Exige dados nos `dias` dias consecutivos e janela cheia."""
    liq = [d for d in liquidadas(ops) if d.get('origem') != 'legado']
    be = breakeven(liq, payout)
    if be is None or len(liq) < janela:
        return {'alerta': False, 'motivo': 'dados_insuficientes',
                'breakeven': be}
    por_dia = {}
    for i, d in enumerate(liq):
        por_dia[_dia_brt(d['decided_at'])] = i + 1
    ult = max(por_dia)
    seq = [ult - k for k in range(dias)]
    if any(x not in por_dia or por_dia[x] < janela for x in seq):
        return {'alerta': False, 'motivo': 'sem_dias_consecutivos',
                'breakeven': be}
    taxas = []
    for x in sorted(seq):
        win = liq[por_dia[x] - janela:por_dia[x]]
        taxas.append(sum(1 for d in win if d['result'] == 'win') / janela)
    return {'alerta': all(t < be for t in taxas), 'motivo': 'ok',
            'breakeven': be, 'taxas': taxas, 'dias': dias}


def _hora_brt(ts):
    return int(((ts + FUSO_BRT_S) % 86400) // 3600)


def por_segmento(ops, payout=None):
    """Acerto por par, por hora BRT e por direcao (so DEMO+REAL, sem
    legado). Cada linha: chave, n, acerto, breakeven do segmento (None se
    nao estimavel) e acima (acerto > breakeven, None sem dado)."""
    liq = liquidadas([d for d in ops if d.get('origem') != 'legado'])
    out = {}
    for nome, chave in (('par', lambda d: d.get('symbol')),
                        ('hora', lambda d: _hora_brt(d['decided_at'])),
                        ('direcao', lambda d: d.get('direction'))):
        grupos = {}
        for d in liq:
            k = chave(d)
            if k is not None:
                grupos.setdefault(k, []).append(d)
        linhas = []
        for k in sorted(grupos, key=str):
            g = grupos[k]
            ac = sum(1 for d in g if d['result'] == 'win') / len(g)
            be = breakeven(g, payout)
            linhas.append({'chave': k, 'n': len(g), 'acerto': ac,
                           'breakeven': be,
                           'acima': None if be is None else ac > be})
        out[nome] = linhas
    return out


def resumo(directory, legado_dir=None, versao_final=None, payout=None):
    ops = carregar_ops(directory, legado_dir)
    por_conta = {}
    for c in ('DEMO', 'REAL', 'legado'):
        sub = [d for d in ops if d.get('origem') == c]
        liq = liquidadas(sub)
        por_conta[c] = {'n': len(liq),
                        'acerto': (sum(1 for d in liq if d['result'] == 'win')
                                   / len(liq) if liq else None)}
    nao_leg = [d for d in ops if d.get('origem') != 'legado']
    return {'por_conta': por_conta,
            'curva': curva_aprendizado(nao_leg, payout=payout),
            'calibracao': calibracao(nao_leg),
            'placar_real': placar_real(ops, versao_final, payout=payout),
            'alerta_queda': alerta_queda(ops, payout=payout),
            'por_segmento': por_segmento(ops, payout=payout)}


ALERTA_ARQUIVO = 'alerta-queda.json'


def grava_alerta(work_root, agora=None, payout=None):
    """Calcula o alerta de queda (so aviso) e grava work_root/
    alerta-queda.json de forma atomica: {alerta, motivo, dias, ts}.
    Devolve o dict gravado, ou None se algo falhar (nunca levanta)."""
    import time
    try:
        root = Path(work_root)
        leg = root / 'legado' / 'ops'
        ops = carregar_ops(root / 'ops', leg if leg.is_dir() else None)
        a = alerta_queda(ops, payout=payout)
        doc = {'alerta': bool(a['alerta']), 'motivo': str(a['motivo']),
               'dias': int(a.get('dias', 3)),
               'ts': int(time.time() if agora is None else agora)}
        tmp = root / (ALERTA_ARQUIVO + '.tmp')
        tmp.write_text(json.dumps(doc, sort_keys=True), encoding='utf-8')
        os.replace(tmp, root / ALERTA_ARQUIVO)
        return doc
    except Exception:
        return None


def le_alerta(work_root, agora=None, max_idade_s=3 * 3600):
    """True/False do alerta gravado; None se ausente, invalido ou velho
    (sem dado = sem aviso, nunca inventa)."""
    import time
    try:
        d = json.loads((Path(work_root) / ALERTA_ARQUIVO).read_text(
            encoding='utf-8'))
        ts = d['ts']
        if type(d['alerta']) is not bool or type(ts) is not int:
            return None
        if (time.time() if agora is None else agora) - ts > max_idade_s:
            return None
        return d['alerta']
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _pct(x):
    return '-' if x is None else '%.1f%%' % (100.0 * x)


def texto(r):
    L = ['=== DESEMPENHO (DEMO e REAL juntos, proveniencia visivel) ===']
    for c, v in r['por_conta'].items():
        L.append('%s: N=%d acerto=%s%s' % (
            c, v['n'], _pct(v['acerto']),
            ' (legado, fora do criterio de 200)' if c == 'legado' else ''))
    cu = r['curva']
    ult = cu['pontos'][-1]['acerto'] if cu['pontos'] else None
    L.append('Curva (janela %d): ultimo=%s break-even=%s pontos=%d' % (
        cu['janela'], _pct(ult), _pct(cu['breakeven']), len(cu['pontos'])))
    L.append('Calibracao (confianca x acerto real):')
    for b in r['calibracao']:
        L.append('  %.1f-%.1f: N=%d prevista=%s real=%s' % (
            b['faixa'][0], b['faixa'][1], b['n'],
            _pct(b['conf_media']), _pct(b['acerto'])))
    p = r['placar_real']
    L.append('Criterio REAL: %d/%d ops da versao final (legado fora), '
             'lucro %s (%.2f), pares acima do break-even %d/%d '
             '(%d com dados)' % (
                 p['ops'], p['meta'], 'SIM' if p['lucro_positivo'] else 'NAO',
                 p['lucro'], p['pares_acima'], p['pares_total'],
                 p['pares_com_dados']))
    for nome in ('par', 'hora', 'direcao'):
        L.append('Por %s:' % nome)
        for s in r.get('por_segmento', {}).get(nome, []):
            L.append('  %s: N=%d acerto=%s break-even=%s' % (
                s['chave'], s['n'], _pct(s['acerto']), _pct(s['breakeven'])))
    a = r['alerta_queda']
    L.append('Alerta de queda: %s' % (
        'ATENCAO acerto da janela abaixo do break-even por %d dias '
        'seguidos (so aviso, nada trava)' % a['dias']
        if a['alerta'] else 'sem alerta (%s)' % a['motivo']))
    return '\n'.join(L)
