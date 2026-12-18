"""Cadeia do stake final (3B rev4: itens 2, 9, 10, 15 + Kelly limitado).

Pura, sem IO, fail-closed: entrada invalida = ValueError (mesmo estilo do
RiskManager). NENHUMA compra acontece aqui; o chamador aplica o resultado.

Ordem aprovada (Quadro 30/11, decisoes 14:41 + correcao 14:42):
1. base: fixo US$1 (padrao) OU Kelly limitado (item 10 + nota Kelly):
   so com kelly_apto=True (>=200 ops E acerto > breakeven+2pp, verificado
   pelo chamador), base = clamp(1% do saldo, US$1, US$5). kelly_apto
   False = SEMPRE US$1, mesmo com saldo grande (nunca assume).
2. tier de confianca (item 2): >=0.65 cheio; [0.55,0.65) metade.
   Filtro sombra de confianca fraca (regra 20) e CHAVE liga/desliga
   (regra20_ativa, painel de configuracoes), PADRAO DESLIGADA:
   desligada, confianca fraca COMPRA no tier metade (motivo
   'regra20_desligada_tier_metade'); ligada, <0.55 = sombra (stake 0,
   so registro) e o item 14 manda o sinal FRACO lateral para a
   sombra - confianca no tier metade ([0.55,0.65)) com regime
   'sideways' vira sombra (motivo 'mercado_lateral_sombra');
   confianca >=0.65 em lateral opera normal e sem regime
   (None/'unknown') nada muda. Toda entrada forcada (forcada=True)
   vira sombra sempre - entrada forcada com dinheiro esta
   APOSENTADA (rev4), fora do alcance da chave.
   Rotulo obrigatorio: enquanto a calibracao nao tem amostra minima
   (100 ops, item 12), a confianca entra com calibrada=False e sai
   rotulada 'bruta_nao_calibrada' - os tiers valem sobre a bruta
   ROTULADA ate a amostra existir (decisao 14:41-a).
3. redutor de streak (item 15): apos 3 perdas seguidas, x0.5 por 1h/5
   bordas (a janela e medida pelo chamador; aqui entra so o multiplicador
   ja decidido, em (0,1]). NUNCA dobra - sem martingale (rev4 item 9).
4. clamp do limite diario de perda (item 9 corrigido 14:42): o limite
   vem VAZIO (None) por padrao = SEM clamp. Com valor configurado
   (wizard/engrenagem), restante = limite - perda_acumulada - reservado;
   stake = min(stake, restante); restante <= 0 = stake 0 com motivo
   'limite_diario_atingido'. Nunca ha default numerico.

Saida: {'stake', 'sombra', 'motivos', 'confianca_rotulo', 'base'}.
stake arredondado em 2 casas; o minimo de plataforma e responsabilidade
do chamador (fonte verificada, fail-closed como em size_stake).
"""

TIERS = ((0.65, 1.0), (0.55, 0.5))  # (piso_inclusivo, multiplicador)
BASE_FIXA_USD = 1.0
KELLY_FRACAO = 0.01
KELLY_MIN_USD = 1.0
KELLY_MAX_USD = 5.0
# issue 61: gate do Kelly (item 10) - amostra minima e margem sobre o
# breakeven. O clamp/base acima nao muda.
KELLY_MIN_OPS = 200
KELLY_MARGEM = 0.02


def kelly_apto_de_ops(ops):
    """issue 61: True somente com >=200 ops liquidadas (win/loss) E
    acerto > breakeven(payout medio) + 2pp. Empate sai da contagem.
    Qualquer duvida (entrada invalida, payout fora do TOTAL, resultado
    desconhecido) = False, fail-closed. Pura, sem IO."""
    from engine.storage.medidor_estatistica import breakeven
    try:
        lista = list(ops)
    except TypeError:
        return False
    wins = 0
    n = 0
    payout_soma = 0.0
    for op in lista:
        if type(op) is not dict:
            return False
        resultado = op.get('result')
        if resultado not in ('win', 'loss', 'empate'):
            return False
        payout = op.get('payout')
        if type(payout) not in (int, float) or isinstance(payout, bool):
            return False
        payout = float(payout)
        if payout != payout or payout in (float('inf'), float('-inf')) \
                or payout <= 1.0:
            return False
        if resultado == 'empate':
            continue
        n += 1
        wins += 1 if resultado == 'win' else 0
        payout_soma += payout
    if n < KELLY_MIN_OPS:
        return False
    acerto = wins / n
    return acerto > breakeven(payout_soma / n) + KELLY_MARGEM


def _num(nome, v, *, positivo=False, nao_negativo=False):
    if type(v) not in (int, float) or isinstance(v, bool):
        raise ValueError('%s invalido' % nome)
    f = float(v)
    if f != f or f in (float('inf'), float('-inf')):
        raise ValueError('%s invalido' % nome)
    if positivo and f <= 0:
        raise ValueError('%s deve ser positivo' % nome)
    if nao_negativo and f < 0:
        raise ValueError('%s deve ser >= 0' % nome)
    return f


def _base(kelly_apto, saldo):
    if kelly_apto is not True:
        return BASE_FIXA_USD, 'fixa_usd1'
    s = _num('saldo', saldo, positivo=True)
    return min(max(KELLY_FRACAO * s, KELLY_MIN_USD), KELLY_MAX_USD), 'kelly_limitado'


def e_sombra_lateral_fraca(confianca, regime, *, forcada=False,
                           regra20_ativa=False):
    """Predicado do item 14, apos validar a entrada e calibrar a confianca."""
    # Regra 20 desligada (padrao) = nunca sombra por lateral fraco.
    return (regra20_ativa is True and regime == 'sideways'
            and forcada is not True
            and TIERS[1][0] <= confianca < TIERS[0][0])


def stake_final(*, confianca, calibrada, forcada=False, kelly_apto=False,
                saldo=None, mult_streak=1.0, limite_diario_usd=None,
                perda_acumulada_usd=0.0, reservado_usd=0.0, regime=None,
                regra20_ativa=False):
    """Calcula o stake final pela cadeia aprovada. Veja docstring do modulo.

    regime: None (sem informacao = comportamento atual) ou um dos
    valores de engine.models.Regime ('trend','sideways','volatile',
    'unknown'); 'unknown' equivale a None (nunca bloqueia). Qualquer
    outro valor = ValueError (fail-closed)."""
    conf = _num('confianca', confianca)
    if not 0.0 <= conf <= 1.0:
        raise ValueError('confianca fora de [0,1]')
    if type(calibrada) is not bool:
        raise ValueError('calibrada deve ser bool')
    if type(forcada) is not bool:
        raise ValueError('forcada deve ser bool')
    if type(regra20_ativa) is not bool:
        raise ValueError('regra20_ativa deve ser bool')
    if regime is not None and regime not in ('trend', 'sideways',
                                            'volatile', 'unknown'):
        raise ValueError('regime invalido')
    mult = _num('mult_streak', mult_streak)
    if not 0.0 < mult <= 1.0:
        raise ValueError('mult_streak fora de (0,1] - nunca dobra')
    base, base_nome = _base(kelly_apto, saldo)
    motivos = ['base_%s' % base_nome]
    rotulo = 'calibrada' if calibrada else 'bruta_nao_calibrada'
    if not calibrada:
        motivos.append('confianca_bruta_rotulada')
    sombra = False
    stake = base
    if forcada:
        sombra = True
        motivos.append('entrada_forcada_vira_sombra')
    else:
        mult_tier = 0.0
        for piso, m in TIERS:
            if conf >= piso:
                mult_tier = m
                break
        if mult_tier == 0.0 and regra20_ativa:
            sombra = True
            motivos.append('confianca_abaixo_0.55_sombra')
        elif e_sombra_lateral_fraca(conf, regime,
                                    regra20_ativa=regra20_ativa):
            # Item 14: mercado lateral + sinal fraco (tier metade) =
            # sombra (regra 20 ligada). Sinal registrado, nunca operado.
            sombra = True
            motivos.append('mercado_lateral_sombra')
        else:
            if mult_tier == 0.0:
                # Regra 20 desligada (padrao): confianca fraca compra
                # no tier metade, nunca stake cheio.
                mult_tier = TIERS[1][1]
                motivos.append('regra20_desligada_tier_metade')
            stake = base * mult_tier
            if mult_tier < 1.0:
                motivos.append('tier_metade')
    if not sombra and mult < 1.0:
        stake *= mult
        motivos.append('streak_reduz_metade')
    if not sombra and limite_diario_usd is not None:
        lim = _num('limite_diario_usd', limite_diario_usd, positivo=True)
        perda = _num('perda_acumulada_usd', perda_acumulada_usd,
                     nao_negativo=True)
        res = _num('reservado_usd', reservado_usd, nao_negativo=True)
        restante = lim - perda - res
        if restante <= 0:
            stake = 0.0
            motivos.append('limite_diario_atingido')
        elif stake > restante:
            stake = restante
            motivos.append('stake_clamp_limite_diario')
    if sombra:
        stake = 0.0
    return {'stake': round(stake, 2), 'sombra': sombra, 'motivos': motivos,
            'confianca_rotulo': rotulo, 'base': round(base, 2)}
