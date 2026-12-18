"""Plano por borda (ligacao 3B): combina a politica multi-par
(item 1+16) com a cadeia do stake (itens 2/9/10/15) e devolve, por
contrato, o que fazer: abrir com stake X ou registrar em SOMBRA.

Pura, sem IO. NENHUMA reserva/compra aqui: a reserva atomica por par
(mesmo codigo de hoje) consome este plano no dispatch, com o gate
pre-dispatch por contrato (hotfix 4) intacto. Ordem: seleciona()
filtra teto/perna/direcao-oposta/sintetico; cada aprovado passa pela cadeia do
stake; sombra=True = SEM reserva (so registro, regra 20 ligada; padrao
DESLIGADA = confianca fraca compra no tier metade). Sem teto
numerico de pares no default (universo inteiro; direcao oposta
no mesmo par e perna repetida seguem). O clamp do
limite diario de cada candidato ja desconta o stake dos planos
aprovados antes dele na MESMA borda (reservado em cascata).
"""
from engine.data.multi_par_politica import MAX_PARES_BORDA, seleciona
from engine.risk.stake_cadeia import e_sombra_lateral_fraca, stake_final


def plano_borda(candidatos, ativos, *, calibrada, kelly_apto=False,
                saldo=None, mult_streak=1.0, limite_diario_usd=None,
                perda_acumulada_usd=0.0, reservado_usd=0.0,
                max_pares=MAX_PARES_BORDA, regra20_ativa=False):
    """Retorna {'planos': [...], 'recusados': [...]}.
    planos: [{'symbol','direction','stake','sombra','motivos',
    'confianca','confianca_rotulo'}] em ordem de prioridade."""
    sel = seleciona(
        candidatos, ativos, max_pares=max_pares,
        sombra_sem_disputa=lambda c: e_sombra_lateral_fraca(
            c['confianca'], c.get('regime'), forcada=c.get('forcada'),
            regra20_ativa=regra20_ativa),
    )
    planos = []
    reservado_em_cascata = float(reservado_usd)
    for c in sel['aprovados']:
        r = stake_final(confianca=c['confianca'], calibrada=calibrada,
                        forcada=c.get('forcada') is True,
                        kelly_apto=kelly_apto, saldo=saldo,
                        mult_streak=mult_streak,
                        limite_diario_usd=limite_diario_usd,
                        perda_acumulada_usd=perda_acumulada_usd,
                        reservado_usd=reservado_em_cascata,
                        regime=c.get('regime'), regra20_ativa=regra20_ativa)
        if not r['sombra'] and r['stake'] > 0:
            reservado_em_cascata += r['stake']
        planos.append({'symbol': c['symbol'], 'direction': c['direction'],
                       'stake': r['stake'], 'sombra': r['sombra'],
                       'motivos': r['motivos'],
                       'confianca': c['confianca'],
                       'confianca_rotulo': r['confianca_rotulo']})
    return {'planos': planos, 'recusados': sel['recusados']}


def seleciona_contrato_15min(candidatos):
    """issue 61 item 11: melhor contrato de 15 min por EV/payout.

    Pura, sem IO e sem dispatch: candidatos sao dicts com symbol,
    direction ('CALL'/'PUT'), duration_s (exatamente 900), payout
    (TOTAL > 1) e confianca em [0, 1]. EV por unidade de stake =
    confianca * payout - 1; breakeven = 1 / payout. Vence o maior
    EV; empate desempata por maior payout, maior confianca e ordem
    (symbol, direction), deterministico. Candidato invalido e
    recusado com motivo (fail-closed). Melhor EV <= 0 nao seleciona
    (sem vantagem esperada). Retorna {'selecionado', 'ranking',
    'recusados', 'motivo'}."""
    ranking = []
    recusados = []
    for c in candidatos or []:
        if type(c) is not dict:
            recusados.append({'symbol': None, 'motivo': 'invalido'})
            continue
        symbol = c.get('symbol')
        direction = c.get('direction')
        duration_s = c.get('duration_s')
        payout = c.get('payout')
        confianca = c.get('confianca')
        motivo = None
        if type(symbol) is not str or not symbol:
            motivo = 'symbol_invalido'
        elif direction not in ('CALL', 'PUT'):
            motivo = 'direction_invalida'
        elif type(duration_s) is not int or duration_s != 900:
            motivo = 'duracao_nao_15min'
        elif type(payout) not in (int, float) \
                or isinstance(payout, bool) \
                or payout != payout \
                or payout in (float('inf'), float('-inf')) \
                or payout <= 1.0:
            motivo = 'payout_invalido'
        elif type(confianca) not in (int, float) \
                or isinstance(confianca, bool) \
                or confianca != confianca \
                or confianca in (float('inf'), float('-inf')) \
                or not 0.0 <= confianca <= 1.0:
            motivo = 'confianca_invalida'
        if motivo is not None:
            recusados.append({'symbol': symbol
                              if type(symbol) is str else None,
                              'motivo': motivo})
            continue
        payout = float(payout)
        confianca = float(confianca)
        ranking.append({
            'symbol': symbol, 'direction': direction,
            'duration_s': 900, 'payout': payout,
            'confianca': confianca,
            'breakeven': 1.0 / payout,
            'ev': confianca * payout - 1.0,
            'proposal_id': c.get('proposal_id')
            if type(c.get('proposal_id')) is str else None})
    ranking.sort(key=lambda r: (-r['ev'], -r['payout'], -r['confianca'],
                                r['symbol'], r['direction']))
    if not ranking:
        return {'selecionado': None, 'ranking': [],
                'recusados': recusados, 'motivo': 'sem_candidato_valido'}
    if ranking[0]['ev'] <= 0:
        return {'selecionado': None, 'ranking': ranking,
                'recusados': recusados, 'motivo': 'ev_nao_positivo'}
    return {'selecionado': ranking[0], 'ranking': ranking,
            'recusados': recusados, 'motivo': 'melhor_ev'}
