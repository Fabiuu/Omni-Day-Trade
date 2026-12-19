"""Peso por regime de mercado (item 17).

O regime de mercado modula o peso de politica do agente: em cada regime,
o agente que historicamente acerta mais naquele regime tem mais voz, e o
que erra mais tem menos. O voto nao muda — so o peso, dentro de [0,5; 2,0].

Espelha engine/data/peso_scorecard.py (item 5): a mesma juncao do journal
(order_intents JOIN decisions JOIN signals, state='settled') + os votos
da agents-memory (agent_learning.iter_settlement_records), acrescida de
signals.regime. Granularidade agente+regime, SEM par (decisao do Quest:
com par a amostra fica rasa demais). Amostra minima 30 ops liquidadas no
regime (decisao do Quest); sem amostra -> fator 1,0 (neutro).

Composicao SEM contagem dupla (licao do item 5): Beta, scorecard e regime
leem os MESMOS acertos/erros (fatiados por par, por direcao e por regime).
Cada fator novo entra como raiz quadrada, como o item 5:
    final = base * sqrt(mult_scorecard) * sqrt(mult_regime)
O peso de entrada desta funcao JA traz o scorecard aplicado (base *
sqrt(mult_scorecard)); aqui aplica-se so o fator de regime:
    final = peso_recebido * sqrt(mult_regime)
com clamp [0,5; 2,0]. Sem regime (None/'unknown') ou sem evidencia
(mult == 1,0) o peso sai byte-identico.

Sem flag nova: vive atras da mesma flag de aprendizado do Beta e do
scorecard (decisao do Quest). O runner NAO escreve em stats_regime_hour
(decisao do Quest: so offline).

Puro e deterministico, sem rede, sem escrita, sem relogio. Fail-closed:
qualquer falha devolve o peso original / lista vazia, nunca derruba o ciclo.
"""
from __future__ import annotations

import math
import sqlite3
from statistics import mean, stdev

from engine.agents.evidence_scorecard import (
    ScoredDecision,
    multiplier,
    return_of,
)
from engine.data.agent_learning import iter_settlement_records

# Amostra minima de ops liquidadas no regime (decisao do Quest, item 17).
# Abaixo disso o fator e 1,0 (neutro) — nunca se ajusta peso com pouca
# evidencia. O multiplier tambem recebe min_evidence=30 (o gate e duplo).
MIN_AMOSTRA_REGIME = 30
# Piso do multiplicador ATIVO (decisao registrada 03/12, issue #143).
# O piso SOMBRA (0,25) fica em evidence_scorecard.FLOOR e nao muda.
PISO_ATIVO = 0.5
# Faixa do peso de politica no perfil forex_v1 (o select valida [0,5, 2]).
PESO_MIN = 0.5
PESO_MAX = 2.0
_REGIMES = ('trend', 'sideways', 'volatile')
_DIRECOES = ('CALL', 'PUT')


def decisoes_regime(conn, work_root, *, broker, product, environment,
                    provenance, extra_symbols=None, conta='DEMO'):
    """Lista de (ScoredDecision, regime) do journal + agents-memory.

    Espelha decisoes_scorecard (item 5), acrescida de signals.regime:
    a mesma juncao PROVADA de relatorio_breakeven.le_operacoes
    (order_intents JOIN decisions JOIN signals, state='settled') e a
    mesma juncao com os votos da agents-memory por contract_id.
    Op sem payout valido, voto sem op, voto com par divergente e profit
    0 (void) ficam fora — nunca se inventa payout nem regime.

    Regime (item 17): signals.regime valido ('trend'/'sideways'/
    'volatile') tem precedencia. Com signals.regime invalido/legado, o
    regime do registro da agents-memory da mesma op e aceito somente
    se for valido e consistente: todos os registros da op (mesmo par)
    que trazem regime tem de trazer o MESMO regime valido; divergencia
    entre registros, regime de memoria invalido, ausencia de regime na
    memoria ou divergencia memoria != signals valido deixam a op fora.

    broker/product/environment/provenance sao o contexto fixo do runner
    (explicitos, sem default inventado): quem chama diz a origem. conta
    filtra as duas fontes para a mesma conta (default DEMO, a do runner).

    generated_ts = settle_epoch (conservador: o registro so pode ter sido
    gerado na liquidacao). decided_ts = created_ms // 1000.
    approve = o voto do agente foi na direcao operada (o scorecard mede
    o P&L das decisoes que o agente APROVOU). Op com profit 0 = void,
    fora da pontuacao (o score_decisions so pontua win/loss).
    """
    if type(broker) is not str or not broker:
        raise ValueError('broker obrigatorio')
    if type(product) is not str or not product:
        raise ValueError('product obrigatorio')
    if type(environment) is not str or not environment:
        raise ValueError('environment obrigatorio')
    if type(provenance) is not str or not provenance:
        raise ValueError('provenance obrigatorio')
    if type(conta) is not str or conta not in ('DEMO', 'REAL'):
        raise ValueError('conta invalida')
    try:
        rows = conn.execute(
            "SELECT oi.contract_id, s.symbol, s.regime, d.direction,"
            " d.payout, d.duration_s, oi.created_ms, oi.settle_epoch,"
            " oi.settle_profit FROM order_intents oi "
            "JOIN decisions d ON d.id = oi.decision_id "
            "JOIN signals s ON s.id = d.signal_id "
            "WHERE oi.state = 'settled' AND oi.contract_id IS NOT NULL "
            "AND oi.settle_profit IS NOT NULL AND d.conta = ?",
            (conta,)).fetchall()
    except (sqlite3.Error, AttributeError, TypeError, ValueError):
        return []
    ops = {}
    for (contract_id, symbol, regime, direction, payout, duration_s,
         created_ms, settle_epoch, settle_profit) in rows:
        try:
            if type(contract_id) is not int or isinstance(contract_id, bool):
                continue
            if type(symbol) is not str or not symbol:
                continue
            # Item 17: regime invalido/legado NAO descarta a op aqui; a
            # resolucao (signals valido, senao memoria consistente, senao
            # fora) acontece depois da leitura da agents-memory.
            if direction not in _DIRECOES:
                continue
            payout_v = float(payout)
            if not 1.0 < payout_v <= 5.0:
                continue
            if type(duration_s) is not int or isinstance(duration_s, bool) \
                    or duration_s <= 0:
                continue
            if type(created_ms) is not int or isinstance(created_ms, bool) \
                    or created_ms <= 0:
                continue
            if type(settle_epoch) is not int \
                    or isinstance(settle_epoch, bool) or settle_epoch <= 0:
                continue
            profit = float(settle_profit)
            if not math.isfinite(profit):
                continue
            if profit == 0.0:
                continue
            if settle_epoch < created_ms // 1000:
                continue
        except (TypeError, ValueError, OverflowError):
            continue
        ops[contract_id] = {
            'symbol': symbol, 'regime': regime, 'direction': direction,
            'payout': payout_v, 'duration_s': duration_s,
            'decided_ts': created_ms // 1000,
            'resolved_ts': settle_epoch,
            'outcome': 'win' if profit > 0 else 'loss',
        }
    if not ops:
        return []
    decisoes = []
    try:
        from pathlib import Path as _Path
        registros = list(iter_settlement_records(
            _Path(work_root) / 'agents-memory',
            extra_symbols=extra_symbols, conta=conta))
    except Exception:
        return []
    # Item 17: resolve o regime de cada op ANTES de emitir decisoes.
    # signals valido tem precedencia; memoria divergente dele, registros
    # da mesma op divergentes entre si, regime de memoria invalido ou
    # ausencia de regime na memoria com signals invalido = op fora.
    regimes_memoria = {}
    for rec in registros:
        try:
            contract_id = rec.get('contract_id')
            op = ops.get(contract_id)
            if op is None or rec.get('symbol') != op['symbol']:
                continue
            regime_rec = rec.get('regime')
            if regime_rec is None:
                continue
            if type(regime_rec) is not str:
                regime_rec = ('regime-invalido',)
            regimes_memoria.setdefault(contract_id, set()).add(regime_rec)
        except (TypeError, ValueError, AttributeError):
            continue
    for contract_id, op in list(ops.items()):
        da_memoria = regimes_memoria.get(contract_id, set())
        if op['regime'] in _REGIMES:
            if da_memoria and da_memoria != {op['regime']}:
                del ops[contract_id]
        elif len(da_memoria) == 1 \
                and next(iter(da_memoria)) in _REGIMES:
            op['regime'] = next(iter(da_memoria))
        else:
            del ops[contract_id]
    if not ops:
        return []
    for rec in registros:
        try:
            if rec.get('agent_kind') != 'vote':
                continue
            contract_id = rec.get('contract_id')
            op = ops.get(contract_id)
            if op is None:
                continue
            if rec.get('symbol') != op['symbol']:
                continue
            agente = rec.get('agent')
            if type(agente) is not str or not agente:
                continue
            vote = rec.get('vote')
            voto = vote.get('direction') if type(vote) is dict else None
            if voto not in _DIRECOES:
                continue
            decisoes.append((ScoredDecision(
                agent=agente, symbol=op['symbol'],
                direction=op['direction'], duration_s=op['duration_s'],
                broker=broker, product=product, environment=environment,
                provenance=provenance, approve=(voto == op['direction']),
                outcome=op['outcome'], payout=op['payout'],
                decided_ts=op['decided_ts'], resolved_ts=op['resolved_ts'],
                generated_ts=op['resolved_ts']), op['regime']))
        except (TypeError, ValueError, AttributeError):
            continue
    return decisoes


def multiplicador_regime(decisoes, *, agent, regime,
                         min_amostra=MIN_AMOSTRA_REGIME,
                         floor_ativo=PISO_ATIVO):
    """Multiplicador do agente no regime (agente+regime, sem par).

    Agrega as decisoes aprovadas do (agente, regime) e calcula o
    multiplicador com a MESMA regra do scorecard (t_stat dos retornos
    via return_of, SLOPE=0,25, CAP=2,0, piso ATIVO 0,5): sem evidencia
    (n < min_amostra) = 1,0 (neutro, o peso fica intacto). Regime None,
    'unknown' ou invalido = 1,0 (o peso sai byte-identico).
    """
    if type(agent) is not str or not agent:
        return 1.0
    if regime not in _REGIMES:
        return 1.0
    try:
        if type(min_amostra) is not int or isinstance(min_amostra, bool) \
                or min_amostra < 2:
            return 1.0
        if type(floor_ativo) not in (int, float) \
                or isinstance(floor_ativo, bool) \
                or not 0.0 < floor_ativo <= 1.0:
            return 1.0
        retornos = []
        for decisao, reg in (decisoes or ()):
            if reg != regime:
                continue
            if decisao.agent != agent:
                continue
            if not decisao.approve:
                continue
            if decisao.outcome not in ('win', 'loss'):
                continue
            retornos.append(return_of(decisao))
        n = len(retornos)
        if n < min_amostra:
            return 1.0
        t_stat = None
        if n >= 2:
            sd = stdev(retornos)
            if sd > 0:
                t_stat = mean(retornos) / sd * math.sqrt(n)
        return multiplier(t_stat, n, min_evidence=min_amostra,
                          floor=floor_ativo)
    except Exception:
        return 1.0


def aplica_peso_regime(policy_weights, versao, decisoes, *, regime,
                       min_amostra=MIN_AMOSTRA_REGIME,
                       floor_ativo=PISO_ATIVO):
    """Compoe o multiplicador por regime no peso de politica.

    SEM contagem dupla (licao do item 5): a mesma evidencia
    (acertos/erros do agente, dos mesmos registros da agents-memory) ja
    empurra o peso via Beta (agent_learning, no policy_weights de
    entrada) e via scorecard (item 5, ja aplicado no peso de entrada).
    O peso final e a media geometrica do peso de entrada e do peso com
    o multiplicador de regime aplicado:
        final = peso_recebido * sqrt(mult_regime)
    com clamp [0,5, 2,0] (faixa do perfil forex_v1, a que o select
    valida). Sem regime (None/'unknown') ou sem evidencia (mult == 1,0)
    o peso sai byte-identico (o caminho nao toca no valor). A versao
    NAO muda (mesmo padrao de _aplica_fator_numerico). Fail-closed:
    qualquer falha = pesos originais e versao original, sem excecao.
    """
    try:
        if regime not in _REGIMES:
            return policy_weights, versao
        pares = list(policy_weights)
        if not pares:
            return policy_weights, versao
        saida = []
        for agente, peso in pares:
            mult = multiplicador_regime(
                decisoes, agent=agente, regime=regime,
                min_amostra=min_amostra, floor_ativo=floor_ativo)
            base = float(peso)
            if mult == 1.0:
                novo = base
            else:
                novo = base * math.sqrt(mult)
            if novo < PESO_MIN:
                novo = PESO_MIN
            if novo > PESO_MAX:
                novo = PESO_MAX
            texto = ('%.4f' % novo).rstrip('0').rstrip('.') or '1'
            if texto in ('-0', ''):
                texto = '1'
            saida.append((str(agente), texto))
        return tuple(saida), versao
    except Exception:
        return policy_weights, versao
