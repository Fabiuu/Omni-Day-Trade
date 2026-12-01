"""Estudo de base sobre historico longo M15 (decisão registrada,
ordem 13:48: antes do painel "o que aprendeu").

Para cada par, estatisticas de acerto direcional por celula
(hora GMT x sinal) sobre os candles M15 fechados: o sinal apontou o
lado do proximo candle? As celulas publicadas viram PRIOR das pesos
Beta (peso limitado, mesma regra do encolhimento aprovado) e um
resumo curto no contexto das LLMs.

Travas anti-acaso (aprovadas 12:52):
- amostra minima N>=30 por celula no treino (abaixo = celula ausente);
- split 80/20 NO TEMPO: a celula so e publicada se a validacao (20%
  finais, N>=10) confirma o mesmo desvio vs 0.5;
- prior limitado a ~30 operacoes equivalentes (PRIOR_OPS do
  agent_learning);
- taxa historica NAO e garantia: o resumo carrega o aviso;
- recalculo diario incremental fica no runner (cache em disco).

Deterministico, sem rede, sem LLM. Candles: engine.models.Candle
M15 fechados em ordem crescente.
"""
from __future__ import annotations

from engine.data.agent_learning import PRIOR_OPS

MIN_N_TREINO = 30
MIN_N_VALID = 10

SINAIS_ESTUDO = ('rsi_extreme', 'adx_trend', 'bollinger_touch',
                 'candle_pattern', 'plus_di_cross')


def _sinais_frame(candles):
    """Sinais por candle via pandas_ta UMA vez no frame completo.
    Retorna lista de dicts {nome: -1/0/+1} (alinhada aos candles) e
    mascara de validade por indice."""
    import math
    ordered = sorted(candles, key=lambda c: c.epoch)
    import pandas as pd
    import pandas_ta as ta  # noqa: F401 - registra o acessor .ta
    frame = pd.DataFrame(
        {'open': [c.open for c in ordered],
         'high': [c.high for c in ordered],
         'low': [c.low for c in ordered],
         'close': [c.close for c in ordered]},
        index=[c.epoch for c in ordered])
    frame.ta.rsi(length=14, append=True)
    frame.ta.adx(length=14, append=True)
    frame.ta.bbands(length=20, std=2, append=True)
    saida = []
    # leveza (assistente): colunas como arrays float64 (mesmos valores
    # que frame.iloc[i][c]) em vez de uma Series por linha.
    _cols = ('RSI_14', 'ADX_14', 'DMP_14', 'DMN_14',
             'BBU_20_2.0_2.0', 'BBL_20_2.0_2.0', 'close')
    try:
        _arr = [frame[c].to_numpy(dtype='float64') for c in _cols]
    except (TypeError, ValueError, KeyError):
        _arr = None
    for i in range(len(ordered)):
        if _arr is None:
            saida.append(None)
            continue
        try:
            vals = tuple(float(a[i]) for a in _arr)
        except (TypeError, ValueError, KeyError):
            saida.append(None)
            continue
        if any(not math.isfinite(v) for v in vals):
            saida.append(None)
            continue
        rsi, adx, pdi, mdi, bbu, bbl, fecho = vals
        sig = {
            'rsi_extreme': 1 if rsi < 30 else (-1 if rsi > 70 else 0),
            'adx_trend': 1 if adx >= 20 else 0,
            'bollinger_touch': (1 if fecho <= bbl
                                else (-1 if fecho >= bbu else 0)),
            'plus_di_cross': 1 if pdi > mdi else (-1 if pdi < mdi else 0),
        }
        # padrao de candle da propria vela (engolfo/martelo/estrela)
        sig['candle_pattern'] = 0
        if i >= 1:
            a, b = ordered[i - 1], ordered[i]
            corpo_b = b.close - b.open
            range_b = b.high - b.low
            if range_b > 0 and abs(corpo_b) > 0.1 * range_b:
                pavio_inf = min(b.open, b.close) - b.low
                pavio_sup = b.high - max(b.open, b.close)
                corpo_a = a.close - a.open
                if (corpo_b > 0 and pavio_inf >= 2 * abs(corpo_b)
                        and pavio_sup <= abs(corpo_b)):
                    sig['candle_pattern'] = 1
                elif (corpo_b < 0 and pavio_sup >= 2 * abs(corpo_b)
                      and pavio_inf <= abs(corpo_b)):
                    sig['candle_pattern'] = -1
                elif (corpo_b > 0 and corpo_a < 0
                      and b.close >= a.open and b.open <= a.close):
                    sig['candle_pattern'] = 1
                elif (corpo_b < 0 and corpo_a > 0
                      and b.open >= a.close and b.close <= a.open):
                    sig['candle_pattern'] = -1
        saida.append(sig)
    del frame, _arr
    return ordered, saida


def compute_base_study(candles, *, min_n=MIN_N_TREINO,
                       min_n_valid=MIN_N_VALID):
    """{(hora_gmt, sinal): {'rate', 'n', 'n_valid'}} das celulas que
    sobrevivem ao split 80/20 no tempo. Retorno vazio = sem prior
    (fail-closed neutro). Requer >= 200 candles."""
    if type(candles) is not list or len(candles) < 200:
        return {}
    ordered, sinais = _sinais_frame(candles)
    corte = int(len(ordered) * 0.8)
    celulas = {}
    for i in range(len(ordered) - 1):
        sig = sinais[i]
        if sig is None:
            continue
        alta = ordered[i + 1].close > ordered[i].close
        baixa = ordered[i + 1].close < ordered[i].close
        if not (alta or baixa):
            continue
        hora = (ordered[i].epoch // 3600) % 24
        treino = i < corte
        for nome in SINAIS_ESTUDO:
            sinal = sig.get(nome)
            if sinal not in (-1, 1):
                continue
            acertou = (sinal > 0) == alta
            cel = celulas.setdefault((hora, nome),
                                     {'h_t': 0, 'n_t': 0,
                                      'h_v': 0, 'n_v': 0})
            if treino:
                cel['n_t'] += 1
                cel['h_t'] += 1 if acertou else 0
            else:
                cel['n_v'] += 1
                cel['h_v'] += 1 if acertou else 0
    publicado = {}
    for (hora, nome), cel in celulas.items():
        if cel['n_t'] < min_n or cel['n_v'] < min_n_valid:
            continue
        rate_t = cel['h_t'] / cel['n_t']
        rate_v = cel['h_v'] / cel['n_v']
        if (rate_t - 0.5) * (rate_v - 0.5) <= 0:
            continue  # validacao nao confirma o desvio = anti-acaso
        publicado[(hora, nome)] = {'rate': rate_t, 'n': cel['n_t'],
                                   'n_valid': cel['n_v']}
    return publicado


def priors_da_base(estudo, hora_gmt):
    """{sinal: prior_rate} para a hora (0-23), limitado a PRIOR_OPS
    equivalentes. Sem celula = sinal ausente (neutro)."""
    if type(estudo) is not dict or type(hora_gmt) is not int:
        return {}
    return {nome: cel['rate'] for (h, nome), cel in estudo.items()
            if h == hora_gmt and type(cel) is dict
            and type(cel.get('rate')) is float
            and 0.0 < cel['rate'] < 1.0}


def resumo_base_texto(estudo, symbol, *, limite=5):
    """Resumo curto por par para o contexto das LLMs (aviso fixo de
    que taxa historica NAO e garantia). '' sem celulas."""
    if type(estudo) is not dict or not estudo:
        return ''
    linhas = []
    for (hora, nome), cel in sorted(
            estudo.items(), key=lambda kv: -abs(kv[1]['rate'] - 0.5)):
        if len(linhas) >= limite:
            break
        lado = 'alta' if cel['rate'] > 0.5 else 'baixa'
        linhas.append(
            '%s %dh GMT: %s acertou %d%% em %d casos (lado %s)'
            % (symbol, hora, nome, round(cel['rate'] * 100),
               cel['n'], lado))
    if not linhas:
        return ''
    return ('Estudo de base M15 (taxa historica, NAO e garantia): '
            + '; '.join(linhas))


# compat: PRIOR_OPS reexportado para o wiring do peso limitado
__all__ = ['MIN_N_TREINO', 'MIN_N_VALID', 'SINAIS_ESTUDO',
           'compute_base_study', 'priors_da_base', 'resumo_base_texto',
           'PRIOR_OPS']
