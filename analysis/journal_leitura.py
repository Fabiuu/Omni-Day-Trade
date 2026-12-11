"""Leitura SOMENTE do journal SQLite do motor (itens 1, 11 e 12).

So leitura: abre em modo read-only (URI mode=ro + PRAGMA query_only=ON),
nunca escreve no banco. Fail-closed: arquivo ausente, symlink, tabela
ausente ou linha invalida => erro claro (abre_journal) ou [] (leituras),
nunca inventa dado.

Juncoes usadas (mesmas do motor, so leitura):
- operacoes liquidadas: order_intents JOIN decisions JOIN signals,
  state='settled' AND settle_profit IS NOT NULL (a mesma de
  engine/data/journal_ops.ops_liquidadas e de
  engine/storage/medidor_acerto._le_operacoes); aqui com decision_id
  para ligar votos -> decisao -> resultado.
- entrada forcada: decisions.reasons (JSON) com "quorum=nao" E
  "desempate=" (a mesma marca de
  engine/application/forex_decision_evidence._forced_entry_persistida).
- payout do sinal: registro payout_sinal no payload JSON da tabela
  journal (o mesmo de engine/storage/payout_sinal_medicao).
"""
from __future__ import annotations

import json
import math
import sqlite3
from pathlib import Path

from engine.ops.linkguard import is_link
from engine.storage.payout_sinal_medicao import TOLERANCIA_DIVERGENCIA_PAYOUT


def abre_journal(caminho):
    """Conexao read-only do journal SQLite. Levanta ValueError com
    motivo claro quando o arquivo nao existe, e symlink ou nao e um
    banco valido."""
    p = Path(caminho)
    if any(is_link(q) for q in (p, *p.parents)):
        raise ValueError('symlink_forbidden')
    if not p.is_file():
        raise ValueError('database_required')
    try:
        conn = sqlite3.connect('file:' + str(p) + '?mode=ro', uri=True,
                                timeout=5)
        conn.execute('PRAGMA query_only=ON')
        conn.execute('PRAGMA busy_timeout=3000')
        conn.execute('SELECT 1 FROM sqlite_master LIMIT 1').fetchone()
    except sqlite3.Error as e:
        raise ValueError('database_invalido: %s' % e)
    return conn


def le_decisoes(conn):
    """Decisoes com simbolo e epoch do sinal. [] em erro de leitura."""
    try:
        rows = conn.execute(
            'SELECT d.id, d.signal_id, s.symbol, s.epoch, d.direction, '
            'd.payout, d.duration_s, d.approved, d.stake, d.reasons, d.conta '
            'FROM decisions d JOIN signals s ON s.id = d.signal_id '
            'ORDER BY d.id').fetchall()
    except sqlite3.Error:
        return []
    out = []
    for (did, sid, symbol, epoch, direction, payout, duration_s, approved,
         stake, reasons, conta) in rows:
        if type(symbol) is not str or not symbol:
            continue
        try:
            epoch_i = int(epoch)
        except (TypeError, ValueError):
            continue
        out.append({'decision_id': did, 'signal_id': sid, 'symbol': symbol,
                    'epoch': epoch_i, 'direction': direction,
                    'payout': payout, 'duration_s': duration_s,
                    'approved': approved, 'stake': stake,
                    'reasons': reasons if type(reasons) is str else '',
                    'conta': conta})
    return out


def le_votos(conn):
    """Votos por sinal. [] em erro de leitura."""
    try:
        rows = conn.execute(
            'SELECT signal_id, agent_name, approve, confidence, conta '
            'FROM votes ORDER BY signal_id, agent_name').fetchall()
    except sqlite3.Error:
        return []
    out = []
    for sid, agent, approve, confidence, conta in rows:
        if type(agent) is not str or not agent:
            continue
        out.append({'signal_id': sid, 'agent_name': agent,
                    'approve': approve, 'confidence': confidence,
                    'conta': conta})
    return out


def le_decisoes_liquidadas(conn):
    """Decisoes liquidadas (settled, com lucro valido), com decision_id.
    [] em erro de leitura. Lucro > 0 = win, senao loss."""
    try:
        rows = conn.execute(
            'SELECT oi.decision_id, s.symbol, oi.settle_profit, '
            'oi.created_ms, oi.settle_epoch FROM order_intents oi '
            'JOIN decisions d ON d.id = oi.decision_id '
            'JOIN signals s ON s.id = d.signal_id '
            "WHERE oi.state = 'settled' AND oi.settle_profit IS NOT NULL "
            'ORDER BY oi.created_ms').fetchall()
    except sqlite3.Error:
        return []
    out = []
    for did, symbol, profit, created_ms, settle_epoch in rows:
        try:
            p = float(profit)
            if not math.isfinite(p):
                continue
            decided_at = int(created_ms) // 1000
        except (TypeError, ValueError, OverflowError):
            continue
        if type(symbol) is not str or not symbol:
            continue
        out.append({'decision_id': did, 'symbol': symbol,
                    'decided_at': decided_at, 'settle_epoch': settle_epoch,
                    'result': 'win' if p > 0 else 'loss', 'profit': p})
    return out


def le_payout_sinal(conn):
    """Registros payout_sinal do payload JSON da tabela journal.
    Aceita payload com chave 'payout_sinal' (dict) ou o proprio
    payload como registro (com payout_disponivel/payout_usado).
    Registros invalidos sao ignorados (fail-closed). [] em erro."""
    try:
        rows = conn.execute(
            'SELECT payload FROM journal ORDER BY id').fetchall()
    except sqlite3.Error:
        return []
    out = []
    for (payload,) in rows:
        try:
            d = json.loads(payload)
        except (TypeError, ValueError):
            continue
        if type(d) is not dict:
            continue
        reg = d.get('payout_sinal')
        if reg is None and 'payout_disponivel' in d and 'payout_usado' in d:
            reg = d
        if type(reg) is not dict:
            continue
        try:
            disp = float(reg.get('payout_disponivel'))
            usado = float(reg.get('payout_usado'))
            if not (math.isfinite(disp) and math.isfinite(usado)):
                continue
            div = reg.get('divergencia')
            div_f = float(div) if div is not None else round(abs(disp - usado), 6)
            if not math.isfinite(div_f):
                continue
        except (TypeError, ValueError):
            continue
        out.append({'payout_disponivel': disp, 'payout_usado': usado,
                    'divergencia': div_f,
                    'divergente': bool(reg.get(
                        'divergente',
                        div_f > TOLERANCIA_DIVERGENCIA_PAYOUT)),
                    'fonte': reg.get('payout_fonte'),
                    'symbol': d.get('symbol'),
                    'decision_id': d.get('decision_id')})
    return out


def eh_entrada_forcada(reasons):
    """True quando reasons (JSON str) marca entrada forcada: contem
    "quorum=nao" E "desempate=". Mesma marca do motor."""
    if type(reasons) is not str:
        return False
    return '"quorum=nao"' in reasons and '"desempate=' in reasons
