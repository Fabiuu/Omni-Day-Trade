"""Peso ativo do scorecard por par (item 5, ligacao do contrato #143).

O multiplicador do evidence_scorecard era SOMBRA (diagnostico): calculado
por (agente, par, direcao, ...) mas nunca alimentava um peso ativo. Este
modulo liga ele de ponta a ponta como fator do peso de politica por par.

Decisao registrada 03/12 (issue #143): quando o scorecard vira peso ativo,
o piso sobe de 0,25 para 0,5. As constantes SOMBRA de evidence_scorecard.py
(MIN_EVIDENCE=20, SLOPE=0,25, FLOOR=0,25, CAP=2,0) NAO mudam (o teste de pin
da #143 continua verde); o multiplicador ATIVO e recomputado de t_stat/n
com floor=0,5 aqui.

Fonte dos dados (sem inventar nada):
- journal (read-only): a op liquidada com payout (mesma juncao PROVADA de
  relatorio_breakeven.le_operacoes: order_intents JOIN decisions JOIN
  signals, state='settled'). Op sem payout valido = fora (nunca inventado).
- agents-memory (read-only): o voto por agente da op, via
  agent_learning.iter_settlement_records, chaveado por contract_id.
  Voto sem op correspondente = fora; op sem voto = fora (o scorecard
  pontua DECISOES com voto, nao a operacao sozinha).

Puro e deterministico, sem rede, sem escrita, sem relogio. Fail-closed:
qualquer falha devolve o peso original / lista vazia, nunca derruba o ciclo.
"""
from __future__ import annotations

import math
import sqlite3

from engine.agents.evidence_scorecard import (
    ScoredDecision,
    multiplier,
)
from engine.data.agent_learning import iter_settlement_records

# Piso do multiplicador ATIVO (decisao registrada 03/12, issue #143).
# O piso SOMBRA (0,25) fica em evidence_scorecard.FLOOR e nao muda.
PISO_ATIVO = 0.5
# Faixa do peso de politica no perfil forex_v1 (o select valida [0,5, 2]).
PESO_MIN = 0.5
PESO_MAX = 2.0
_DIRECOES = ('CALL', 'PUT')


def decisoes_scorecard(conn, work_root, *, broker, product, environment,
                       provenance, extra_symbols=None, conta='DEMO'):
    """Lista de ScoredDecision do journal + agents-memory (read-only).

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
            "SELECT oi.contract_id, s.symbol, d.direction, d.payout,"
            " d.duration_s, oi.created_ms, oi.settle_epoch,"
            " oi.settle_profit FROM order_intents oi "
            "JOIN decisions d ON d.id = oi.decision_id "
            "JOIN signals s ON s.id = d.signal_id "
            "WHERE oi.state = 'settled' AND oi.contract_id IS NOT NULL "
            "AND oi.settle_profit IS NOT NULL AND d.conta = ?",
            (conta,)).fetchall()
    except (sqlite3.Error, AttributeError, TypeError, ValueError):
        return []
    ops = {}
    for (contract_id, symbol, direction, payout, duration_s, created_ms,
         settle_epoch, settle_profit) in rows:
        try:
            if type(contract_id) is not int or isinstance(contract_id, bool):
                continue
            if type(symbol) is not str or not symbol:
                continue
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
            'symbol': symbol, 'direction': direction, 'payout': payout_v,
            'duration_s': duration_s, 'decided_ts': created_ms // 1000,
            'resolved_ts': settle_epoch,
            'outcome': 'win' if profit > 0 else 'loss',
        }
    if not ops:
        return []
    decisoes = []
    try:
        from pathlib import Path as _Path
        registros = iter_settlement_records(
            _Path(work_root) / 'agents-memory',
            extra_symbols=extra_symbols, conta=conta)
    except Exception:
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
            decisoes.append(ScoredDecision(
                agent=agente, symbol=op['symbol'],
                direction=op['direction'], duration_s=op['duration_s'],
                broker=broker, product=product, environment=environment,
                provenance=provenance, approve=(voto == op['direction']),
                outcome=op['outcome'], payout=op['payout'],
                decided_ts=op['decided_ts'], resolved_ts=op['resolved_ts'],
                generated_ts=op['resolved_ts']))
        except (TypeError, ValueError, AttributeError):
            continue
    return decisoes


def multiplicador_par(scores, *, agent, symbol, floor_ativo=PISO_ATIVO):
    """Multiplicador ATIVO do agente no par.

    Agrega as linhas do scorecard do (agente, par) nas direcoes: media
    ponderada por n dos multiplicadores por direcao, cada um recomputado
    com floor_ativo (0,5, decisao #143). Sem evidencia (nenhuma linha, ou
    n < MIN_EVIDENCE em todas as direcoes, o que ja devolve 1,0 no
    multiplier) = 1,0 (neutro, o peso fica intacto). Direcao sem evidencia
    nao dilui a outra (o peso e por n, e n=0 nao entra na media).
    """
    if type(agent) is not str or not agent:
        return 1.0
    if type(symbol) is not str or not symbol:
        return 1.0
    try:
        if type(floor_ativo) not in (int, float) \
                or isinstance(floor_ativo, bool) \
                or not 0.0 < floor_ativo <= 1.0:
            return 1.0
        total_n = 0
        soma = 0.0
        for s in (scores or ()):
            if s.agent != agent or s.symbol != symbol:
                continue
            mult = multiplier(s.t_stat, s.n, floor=floor_ativo)
            soma += mult * s.n
            total_n += s.n
    except Exception:
        return 1.0
    if total_n <= 0:
        return 1.0
    return soma / total_n


def aplica_peso_scorecard(policy_weights, versao, scores, *, symbol,
                          floor_ativo=PISO_ATIVO):
    """Compoe o multiplicador do scorecard no peso de politica por par.

    SEM contagem dupla (item 5, revisao do Quest): a mesma evidencia
    (acertos/erros do agente no par, dos mesmos registros da
    agents-memory) ja empurra o peso via Beta (agent_learning, no
    policy_weights de entrada). Multiplicar o mult por cima contaria
    duas vezes. O peso final e a media geometrica do peso de entrada
    (so Beta) e do peso com o multiplicador aplicado (Beta + scorecard):
        final = sqrt(base * (base * mult)) = base * sqrt(mult)
    com clamp [0,5, 2,0] (faixa do perfil forex_v1, a que o select
    valida). Sem evidencia (mult == 1,0) o peso sai byte-identico
    (o caminho nao toca no valor). A versao NAO muda (mesmo padrao
    de _aplica_fator_numerico). Fail-closed: qualquer falha = pesos
    originais e versao original, sem excecao.
    """
    try:
        if type(symbol) is not str or not symbol:
            return policy_weights, versao
        pares = list(policy_weights)
        if not pares:
            return policy_weights, versao
        saida = []
        for agente, peso in pares:
            mult = multiplicador_par(scores, agent=agente, symbol=symbol,
                                     floor_ativo=floor_ativo)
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
