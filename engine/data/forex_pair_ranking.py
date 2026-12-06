"""v22x36f (item 6, aprovado registro+ formula 12:40):
ranking composto dos 25 pares forex (Rise/Fall 15 min).

score = 0.5*payout + 0.3*sinal + 0.2*historico, cada componente em
[0,1]; componente sem amostra = NEUTRO 0.5 (pouca amostra nunca vira
extremo). Amostra minima do historico (item 3+10): o hit_rate do par
so entra no ranking com >= MIN_OPS_HISTORICO fechamentos
(historico_com_amostra_minima); abaixo disso o componente fica
NEUTRO - um par com 1 derrota nao e penalizado nem um com 1 vitoria
e premiado. Par em janela bloqueada ou sem feed fresco NAO ranqueia
(fail-closed) - o filtro fica no chamador.

- payout: payout bruto real (sonda read-only de proposal, cache curto
  no runner), normalizado (payout - 1) preso em [0,1].
- sinal: placar deterministico do analista tecnico no par (0..3 -> /3),
  neutro sem indicadores validos.
- historico: hit_rate do par na memoria (pair_memory, nunca podada),
  neutro sem fechamentos.

Janelas bloqueadas: horarios do trading_times da Deriv varridos pelo
registro de dados: seg-sex abre 00:00:00 fecha 23:59:59, sexta fecha cedo 20:55,
feriados 2026-12-25 e 2027-01-01. O trading_times NAO nomeia fuso;
o motor ja trata janelas de contrato provadas como GMT
(aceite_1_live_demo.py _janela_contrato_ativa), entao estas seguem
GMT com a mesma ressalva documentada - nunca converter para BRT.
"""
from __future__ import annotations

import math

PESO_PAYOUT = 0.5
PESO_SINAL = 0.3
PESO_HISTORICO = 0.2
NEUTRO = 0.5

# Amostra minima do historico por par (itens 3+10): mesma convencao
# do bloqueio par×hora (par_hora_bloqueio.MIN_OPS) e do aprendizado
# por agente (agent_learning.PRIOR_OPS) - 30 fechamentos. Abaixo
# disso o hit_rate NAO entra no ranking (vira NEUTRO).
MIN_OPS_HISTORICO = 30

# Feriados do trading_times (data de mercado GMT): 25/12/2026 e
# 01/01/2027. Fonte: varredura Driver 24/11/2026.
FERIADOS_GMT = frozenset(((2026, 12, 25), (2027, 1, 1)))

# Sexta fecha cedo (GMT): close 20:55:00 (varredura Driver).
SEXTA_FECHA_S = 20 * 3600 + 55 * 60


def _norm_payout(payout):
    """(payout - 1) preso em [0,1]; invalido = None (neutro)."""
    if (type(payout) not in (int, float) or isinstance(payout, bool)
            or not math.isfinite(payout) or payout <= 1.0):
        return None
    return min(1.0, float(payout) - 1.0)


def _norm_sinal(placar):
    """Placar 0..3 -> [0,1]; invalido = None (neutro)."""
    if (type(placar) not in (int, float) or isinstance(placar, bool)
            or not math.isfinite(placar)):
        return None
    return max(0.0, min(1.0, float(placar) / 3.0))


def _norm_historico(hit_rate):
    """hit_rate ja em [0,1]; None/invalido = neutro (sem amostra)."""
    if (type(hit_rate) not in (int, float) or isinstance(hit_rate, bool)
            or not math.isfinite(hit_rate)
            or not 0.0 <= hit_rate <= 1.0):
        return None
    return float(hit_rate)


def historico_com_amostra_minima(stats, *, min_ops=MIN_OPS_HISTORICO):
    """Hit_rate do par para o ranking, com amostra minima (itens 3+10).

    `stats` e o dict de pair_memory.pair_stats ({'trades', 'wins',
    'losses', 'hit_rate', ...}). Retorna o hit_rate SOMENTE quando o
    par tem >= min_ops fechamentos; abaixo disso retorna None (o
    componente historico fica NEUTRO no composite_score). Sem amostra
    suficiente o par NAO e penalizado nem premiado: 1 derrota (0/1)
    nao derruba o ranking e 1 vitoria (1/1) nao o promove.

    Fail-closed: stats invalido, trades invalido/negativo, hit_rate
    invalido/fora de [0,1] ou min_ops invalido (usa o default) =
    None. NUNCA inventa hit_rate: pair_stats cru segue intacto para
    a medicao (o dado bruto e a fonte de verdade)."""
    if type(min_ops) is not int or isinstance(min_ops, bool) \
            or min_ops <= 0:
        min_ops = MIN_OPS_HISTORICO
    if type(stats) is not dict:
        return None
    trades = stats.get('trades')
    if type(trades) is not int or isinstance(trades, bool) or trades < 0:
        return None
    if trades < min_ops:
        return None
    return _norm_historico(stats.get('hit_rate'))


def composite_score(payout, sinal, hit_rate, *, peso_payout=PESO_PAYOUT,
                    peso_sinal=PESO_SINAL, peso_historico=PESO_HISTORICO):
    """Score composto em [0,1]; componente ausente entra NEUTRO.

    Retorna None se algum peso for invalido (fail-closed do chamador,
    nunca score inventado)."""
    for peso in (peso_payout, peso_sinal, peso_historico):
        if (type(peso) not in (int, float) or isinstance(peso, bool)
                or not math.isfinite(peso) or peso < 0):
            return None
    p = _norm_payout(payout)
    s = _norm_sinal(sinal)
    h = _norm_historico(hit_rate)
    return (peso_payout * (NEUTRO if p is None else p)
            + peso_sinal * (NEUTRO if s is None else s)
            + peso_historico * (NEUTRO if h is None else h))


def fator_vol_ranking(returns, *, recentes=1440, piso=0.5):
    """Fator REDUTOR [piso, 1.0] pela volatilidade realizada da janela
    longa (calibracao de vol no ranking, decisão registrada, fila 13:48).

    vol = desvio-padrao (populacional) dos returns M1. Fator 1.0
    quando a vol do ultimo dia (ultimas `recentes` amostras) <= vol
    da janela inteira; encolhe com MEIA forca conforme a razao sobe
    (fator = 1 - 0.5*(1 - base/rec)), nunca abaixo do piso, nunca
    acima de 1.0 (REDUTOR apenas: calibracao nunca promove par).
    Entrada invalida/curta/base zero = 1.0 (neutro)."""
    if type(returns) not in (list, tuple) or len(returns) < 31:
        return 1.0
    vals = [float(r) for r in returns
            if type(r) in (int, float) and not isinstance(r, bool)
            and math.isfinite(r)]
    if len(vals) < 31:
        return 1.0
    if (type(recentes) is not int or isinstance(recentes, bool)
            or recentes < 2):
        recentes = 1440
    base = vals
    rec = vals[-recentes:] if len(vals) > recentes else vals
    def _std(xs):
        m = sum(xs) / len(xs)
        return math.sqrt(sum((x - m) ** 2 for x in xs) / len(xs))
    vb = _std(base)
    vr = _std(rec)
    if not (math.isfinite(vb) and math.isfinite(vr)) or vb <= 0:
        return 1.0
    if vr <= vb:
        return 1.0
    fator = 1.0 - 0.5 * (1.0 - vb / vr)
    return max(float(piso), min(1.0, fator))


def rank_candidates(candidatos, *, sinais=None, historico=None,
                    vol=None):
    """Ordena candidatos (shape _candidatos_universo: symbol, payout,
    feed_ok) pelo score composto, melhor primeiro. Empate preserva a
    ordem de entrada. Par sem feed fresco (feed_ok False) NAO entra
    (fail-closed); payout None entra neutro (nao zera o par).
    sinais/historico: {symbol: placar}/{symbol: hit_rate} opcionais.
    Kwarg ADITIVO vol (calibracao de vol, decisão registrada): {symbol:
    fator REDUTOR em [0,1]} multiplica o score final (nunca sobe);
    default None = legado byte-identico.
    Retorna [{'symbol', 'score', 'payout', 'sinal', 'historico'}]."""
    sinais = sinais if type(sinais) is dict else {}
    historico = historico if type(historico) is dict else {}
    vol = vol if type(vol) is dict else {}
    out = []
    for cand in (candidatos or []):
        if type(cand) is not dict or cand.get('feed_ok') is not True:
            continue
        symbol = cand.get('symbol')
        if type(symbol) is not str or not symbol:
            continue
        payout = cand.get('payout')
        payout_f = float(payout) if type(payout) is not bool and type(
            payout) in (int, float) else (
            float(str(payout)) if type(payout).__name__ == 'Decimal'
            else None)
        sinal = sinais.get(symbol)
        hist = historico.get(symbol)
        score = composite_score(payout_f, sinal, hist)
        if score is None:
            continue
        fator = vol.get(symbol)
        if (type(fator) in (int, float) and not isinstance(fator, bool)
                and math.isfinite(fator) and 0.0 <= fator < 1.0):
            score = max(0.0, score * float(fator))
        out.append({'symbol': symbol, 'score': score,
                    'payout': payout_f, 'sinal': sinal,
                    'historico': hist})
    out.sort(key=lambda item: -item['score'])
    return out


def janela_bloqueada(now_epoch, *, tm_gmt):
    """True se o instante cai fora do horario de mercado dos 25 pares
    (trading_times GMT, ressalva do cabecalho). tm_gmt: struct_time em
    GMT (time.gmtime(now_epoch)) passado pelo chamador (testavel).
    Regra: sab/dom fechado; seg-qui 00:00:00-23:59:59; sexta fecha
    20:55; feriados (data GMT) fechado o dia inteiro. Formato
    inesperado = fail-open (a sonda read-only decide, como hoje)."""
    try:
        wday = tm_gmt.tm_wday  # seg=0 .. dom=6
        dia = (tm_gmt.tm_year, tm_gmt.tm_mon, tm_gmt.tm_mday)
        segundos = (tm_gmt.tm_hour * 3600 + tm_gmt.tm_min * 60
                    + tm_gmt.tm_sec)
    except (AttributeError, TypeError):
        return False
    if dia in FERIADOS_GMT:
        return True
    if wday >= 5:
        return True
    if wday == 4 and segundos >= SEXTA_FECHA_S:
        return True
    return False
