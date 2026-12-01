"""Aprendizado de parametros dos agentes NUMERICOS (v22x36f etapa 7,
aprovaddecisão registrada/ordem 12:40, ordem confirmada 12:59).

Kairo aprende o peso de cada indicador do placar tecnico a partir das
memorias de liquidacao DEMO (loja agents-memory, campo aditivo
'indicators' da v22x36f-2). Mesma matematica do agent_learning
(Beta encolhido, prior ~30 ops, piso 0.5, teto 2.0): sem amostra o
peso e 1.0 (neutro) e o voto numerico fica byte-identico ao legado.

Regra dura (ordem 12:40): aprendizado NUNCA afrouxa gate - a
elegibilidade (score inteiro >= 2, formula exata do _score_side) e a
direcao NUNCA mudam; o peso aprendido so modula a CONFIANCA do voto
dentro de [0.3, 0.9] e alimenta o painel/relay ('o que aprendeu').
Raiden (filtro de volatilidade) e Tokei (guarda de noticia) NUNCA
recebem peso aprendido: seguem filtros puros.

Leitura de memoria NUNCA podada; registros invalidos/ausentes sao
pulados (fail-closed = neutro), nunca derrubam o ciclo.
"""
from __future__ import annotations

from engine.data.agent_learning import (
    beta_weight, iter_settlement_records, _lado_vencedor, _DIRECOES)

FEATURES_TECNICAS = ('ema_cross', 'macd_hist', 'adx_trend', 'rsi_extreme')

# v22x36f grafico 2/4 (decisão registrada + item 8) e item 13c
# (entry_discipline): os 7 sinais do chart_study + a disciplina de
# entrada entram como features com peso aprendido pela MESMA
# matematica (Beta encolhido, piso 0.5/teto 2.0, sem amostra = 1.0
# neutro). NUNCA mudam direcao/elegibilidade: so modulam confianca.
FEATURES_GRAFICO = ('plus_di_cross', 'stoch_extreme', 'bollinger_touch',
                    'candle_pattern', 'pivot_sr', 'fibonacci_zone',
                    'mtf_trend', 'entry_discipline')


def chart_feature_signals(chart_signals, direction, last_candle=None):
    """{feature: +1/-1/0} dos sinais do grafico para a DIRECAO operada.
    chart_signals = dict do compute_chart_study ({nome: -1/0/+1},
    +1 = CALL); entrada invalida = None. entry_discipline (item 13c):
    +1 quando a ultima vela fechada confirma a direcao (corpo a
    favor), -1 quando contradiz; sem vela valida o sinal fica ausente."""
    if type(chart_signals) is not dict or direction not in _DIRECOES:
        return None
    call = direction == 'CALL'
    out = {}
    for nome in FEATURES_GRAFICO:
        if nome == 'entry_discipline':
            continue
        sinal = chart_signals.get(nome)
        if sinal not in (-1, 0, 1):
            return None
        out[nome] = 0 if sinal == 0 else (1 if ((sinal > 0) == call) else -1)
    if type(last_candle) is dict:
        ab = last_candle.get('open')
        fe = last_candle.get('close')
        if (type(ab) in (int, float) and not isinstance(ab, bool)
                and type(fe) in (int, float) and not isinstance(fe, bool)
                and ab > 0 and fe > 0 and ab == ab and fe == fe
                and ab != fe):
            out['entry_discipline'] = 1 if ((fe > ab) == call) else -1
    return out
_PESO_NEUTRO = 1.0
_CONF_PISO = 0.3
_CONF_TETO = 0.9


def technical_feature_signals(indicators, direction):
    """{feature: +1/-1/0} = contribuicao do indicador para a DIRECAO
    operada, mesma formula do _score_side (engine/agents/analysts.py).
    +1 = a favor, -1 = contra, 0 = neutro. Fora disso = None."""
    if type(indicators) is not dict or direction not in _DIRECOES:
        return None
    ema20 = indicators.get('ema_20')
    ema50 = indicators.get('ema_50')
    macd = indicators.get('macd_hist')
    adx = indicators.get('adx_14')
    rsi = indicators.get('rsi_14')
    vals = (ema20, ema50, macd, adx, rsi)
    for v in vals:
        if (type(v) not in (int, float) or isinstance(v, bool)
                or v != v or v in (float('inf'), float('-inf'))):
            return None
    call = direction == 'CALL'
    out = {}
    out['ema_cross'] = 1 if ((ema20 > ema50) == call) else -1
    out['macd_hist'] = 1 if ((macd > 0) == call) else -1
    out['adx_trend'] = 1 if adx >= 20 else 0
    out['rsi_extreme'] = -1 if ((rsi > 70) if call else (rsi < 30)) else 0
    return out


def feature_hit_stats(directory, *, extra_symbols=None, conta=None,
                      ultimas_n=None):
    """{feature: (acertos, erros)} das memorias de liquidacao com
    indicators, UM registro por operacao (dedup por operation_id).

    Acerto = o sinal do indicador apontou o lado vencedor; sinal 0
    (neutro) nao conta. Registro sem indicators/resultado valido e
    pulado. So vote records contam (control nao tem direcao).
    Grafico 2/4: memorias com 'chart_signals' contam tambem as
    features do estudo (entry_discipline recomputada da vela gravada
    em 'chart_last_candle'); memoria sem os campos = so tecnicas."""
    stats = {f: [0, 0] for f in FEATURES_TECNICAS + FEATURES_GRAFICO}
    vistos = set()
    recentes = []
    for rec in iter_settlement_records(directory,
                                       extra_symbols=extra_symbols,
                                       conta=conta):
        if rec.get('agent_kind') != 'vote':
            continue
        op = rec.get('operation_id')
        if op in vistos:
            continue
        indicators = rec.get('indicators')
        if type(indicators) is not dict:
            continue
        direction = rec.get('direction')
        result = rec.get('result')
        if _lado_vencedor(direction, result) is None:
            continue
        signals = technical_feature_signals(indicators, direction)
        if signals is None:
            continue
        chart = rec.get('chart_signals')
        if type(chart) is dict:
            grafico = chart_feature_signals(
                chart, direction, rec.get('chart_last_candle'))
            if grafico is not None:
                signals.update(grafico)
        vistos.add(op)
        won = result == 'win'
        if ultimas_n is not None:
            st = rec.get('settled_at')
            recentes.append((st if type(st) is int else 0, signals, won))
            continue
        for feature, sinal in signals.items():
            if sinal == 0:
                continue
            if (sinal > 0) == won:
                stats[feature][0] += 1
            else:
                stats[feature][1] += 1
    if ultimas_n is not None:
        # kwarg ADITIVO (anti_overfit): so as N operacoes mais novas por
        # settled_at (desempate pela ordem de leitura). None = legado.
        recentes.sort(key=lambda r: r[0])
        for _st, signals, won in recentes[-int(ultimas_n):]:
            for feature, sinal in signals.items():
                if sinal == 0:
                    continue
                if (sinal > 0) == won:
                    stats[feature][0] += 1
                else:
                    stats[feature][1] += 1
    return {f: (v[0], v[1]) for f, v in stats.items()}


def pesos_features_tecnicas(directory, *, extra_symbols=None,
                            priors=None, conta=None):
    """{feature: {'weight': float, 'hits': int, 'misses': int}} com o
    Beta encolhido do agent_learning (piso 0.5, teto 2.0).
    Kwarg ADITIVO priors (estudo de base, decisão registrada): {feature:
    taxa historica} vira o prior_rate do Beta (limitado a PRIOR_OPS);
    default None = 0.5 neutro, byte-identico."""
    if type(priors) is not dict:
        priors = {}
    return {f: {'weight': beta_weight(
                    h, m, prior_rate=priors.get(f, 0.5)),
                'hits': h, 'misses': m}
            for f, (h, m) in feature_hit_stats(
                directory, extra_symbols=extra_symbols,
                conta=conta).items()}


def confidence_ajustada(base_confidence, signals, pesos):
    """Confianca modulada pela media dos pesos das features ATIVAS
    (sinal != 0), presa em [0.3, 0.9]. Sem features ativas, sem dados
    ou entrada invalida = base inalterada (neutro, fail-closed).
    NUNCA zera o voto e NUNCA muda direcao/elegibilidade."""
    if (type(base_confidence) not in (int, float)
            or isinstance(base_confidence, bool)
            or base_confidence != base_confidence):
        return None
    if type(signals) is not dict or type(pesos) is not dict:
        return base_confidence
    ativos = []
    for feature, sinal in signals.items():
        if sinal == 0:
            continue
        info = pesos.get(feature)
        peso = info.get('weight') if type(info) is dict else None
        if type(peso) in (int, float) and not isinstance(peso, bool):
            ativos.append(float(peso))
    if not ativos:
        return base_confidence
    fator = sum(ativos) / len(ativos)
    if fator == _PESO_NEUTRO:
        return base_confidence
    return max(_CONF_PISO, min(_CONF_TETO, base_confidence * fator))
