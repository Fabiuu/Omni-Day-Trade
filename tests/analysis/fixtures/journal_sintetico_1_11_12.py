"""Fixture SINTETICA: journal SQLite fake para os itens 1, 11 e 12.

NUNCA dado real. Gerada deterministicamente (sem aleatoriedade) com
o MESMO schema do repo (executa engine/storage/schema.sql e
engine/storage/schema_intents.sql), populada com casos de borda para
os 3 itens. Serve so para testar os scripts de analysis/; nao e
evidencia de nada.

Casos de borda incluidos:
- item 1: entrada forcada quorum=nao (aprovada e liquidada), forcada
  com stake 2.0, forcada nao aprovada (approved=0), normal, nao
  liquidada (intent), liquidada sem lucro (settle_profit NULL).
- item 11: payout divergente (1.90 vs 1.75), igual (1.75 vs 1.75),
  no limite da tolerancia (1.80 vs 1.75 -> divergente False), payload
  sem payout_sinal, payout_sinal invalido (None).
- item 12: votos com confianca em varias faixas (0.30 a 0.95),
  win e loss, agente sem dados; n pequeno (amostra_insuficiente
  para o mapa isotonico, que exige 100 ops).

Uso:
    from tests.analysis.fixtures.journal_sintetico_1_11_12 import (
        cria_journal_sintetico)
    db = cria_journal_sintetico(tmp_path / 'journal-sintetico.db')
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

RAIZ_REPO = Path(__file__).resolve().parents[3]
BASE_EPOCH = int(datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp())

AGENTES = ('favor', 'contra', 'analyst_technical', 'analyst_volatility',
           'analyst_news', 'entry_timer', 'timemachine',
           'analyst_context_score', 'synthesis', 'multiround_debate',
           'risk_debate')


def _exec_schema(conn):
    for nome in ('engine/storage/schema.sql',
                 'engine/storage/schema_intents.sql'):
        conn.executescript((RAIZ_REPO / nome).read_text(encoding='utf-8'))


def cria_journal_sintetico(caminho, *, seed=42):
    """Cria o journal SQLite SINTETICO em `caminho` e devolve o Path.
    Deterministico: ignora `seed` (mantido so para compatibilidade de
    assinatura); mesmas linhas em toda execucao."""
    _ = seed
    p = Path(caminho)
    if p.exists():
        p.unlink()
    conn = sqlite3.connect(str(p))
    try:
        _exec_schema(conn)
        b = BASE_EPOCH
        # sinais: um por decisao (para nao misturar votos entre decisoes)
        sinais = [
            (1, 'frxEURUSD', b, 'tendencia'),
            (2, 'frxGBPUSD', b + 3600, 'lateral'),
            (3, 'frxUSDJPY', b + 7200, 'tendencia'),
            (4, 'frxEURUSD', b + 90000, 'tendencia'),
            (5, 'frxEURUSD', b + 1800, 'tendencia'),
            (6, 'frxGBPUSD', b + 10800, 'lateral'),
            (7, 'frxEURUSD', b + 14400, 'tendencia'),
        ]
        conn.executemany(
            "INSERT INTO signals (id, symbol, epoch, regime, indicators, "
            "conta) VALUES (?, ?, ?, ?, '{}', 'DEMO')", sinais)
        # votos: (signal_id, agent, approve, confidence)
        votos = [
            (1, 'favor', 1, 0.90), (1, 'analyst_technical', 1, 0.65),
            (1, 'contra', 0, 0.30), (1, 'analyst_news', 1, 0.55),
            (2, 'favor', 1, 0.85), (2, 'analyst_technical', 1, 0.60),
            (2, 'contra', 0, 0.40),
            (3, 'favor', 1, 0.95), (3, 'analyst_technical', 1, 0.70),
            (3, 'timemachine', 1, 0.50),
            (4, 'favor', 1, 0.75), (4, 'analyst_technical', 1, 0.55),
            (5, 'favor', 1, 0.80),
            (6, 'favor', 1, 0.70),
            (7, 'favor', 1, 0.60),
        ]
        conn.executemany(
            "INSERT INTO votes (signal_id, agent_name, approve, "
            "confidence, rationale, conta) VALUES (?, ?, ?, ?, '', 'DEMO')",
            votos)
        # decisoes: (id, signal_id, direction, payout, duration, approved,
        #            stake, reasons, conta)
        decisoes = [
            (1, 1, 'CALL', 1.75, 900, 1, 1.0,
             json.dumps(['quorum=nao', 'desempate=CALL']), 'DEMO'),
            (2, 2, 'PUT', 1.75, 900, 1, 1.0,
             json.dumps(['quorum=nao', 'desempate=PUT']), 'DEMO'),
            (3, 3, 'CALL', 1.95, 900, 1, 1.0,
             json.dumps(['quorum=sim']), 'DEMO'),
            (4, 4, 'CALL', 1.75, 900, 1, 2.0,
             json.dumps(['quorum=nao', 'desempate=CALL']), 'DEMO'),
            (5, 5, 'CALL', 1.75, 900, 0, 1.0,
             json.dumps(['quorum=nao', 'desempate=CALL']), 'DEMO'),
            (6, 6, 'PUT', 1.75, 900, 1, 1.0,
             json.dumps(['quorum=sim']), 'DEMO'),
            (7, 7, 'PUT', 1.75, 900, 1, 1.0,
             json.dumps(['quorum=nao', 'desempate=PUT']), 'DEMO'),
        ]
        conn.executemany(
            "INSERT INTO decisions (id, signal_id, direction, payout, "
            "duration_s, approved, stake, reasons, conta) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", decisoes)
        # order_intents: (key, scope, decision_id, proposal, ask, created_ms,
        #                 state, contract_id, order_id, settle_profit,
        #                 settle_status, settle_epoch, settle_digest)
        intents = [
            ('sint-001', 'forex', 1, 'p1', 1.0, b * 1000, 'settled', 101,
             201, '0.75', 'won', b + 900, 'd1'),
            ('sint-002', 'forex', 2, 'p2', 1.0, (b + 3600) * 1000, 'settled',
             102, 202, '-1.0', 'lost', b + 4500, 'd2'),
            ('sint-003', 'forex', 3, 'p3', 1.0, (b + 7200) * 1000, 'settled',
             103, 203, '0.95', 'won', b + 8100, 'd3'),
            ('sint-004', 'forex', 4, 'p4', 2.0, (b + 90000) * 1000, 'settled',
             104, 204, '1.5', 'won', b + 90900, 'd4'),
            ('sint-006', 'forex', 6, 'p6', 1.0, (b + 10800) * 1000, 'intent',
             None, None, None, None, None, None),
            ('sint-007', 'forex', 7, 'p7', 1.0, (b + 14400) * 1000, 'settled',
             107, 207, None, 'unknown', b + 15300, 'd7'),
        ]
        conn.executemany(
            "INSERT INTO order_intents (idempotency_key, scope, "
            "decision_id, proposal_id, ask_price, created_ms, state, "
            "contract_id, order_id, settle_profit, settle_status, "
            "settle_epoch, settle_digest) VALUES "
            "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", intents)
        # journal: payloads payout_sinal (item 11) e um sem medicao
        payloads = [
            ('forex_directional_hold', b * 1000, {
                'symbol': 'frxEURUSD', 'decision_id': 1,
                'payout_sinal': {'payout_disponivel': 1.90,
                                 'payout_fonte': 'deriv_proposal',
                                 'payout_usado': 1.75,
                                 'contrato_duration_s': 900,
                                 'contrato_tipo': 'forex',
                                 'divergencia': 0.15, 'divergente': True}}),
            ('forex_directional_hold', (b + 3600) * 1000, {
                'symbol': 'frxGBPUSD', 'decision_id': 2,
                'payout_sinal': {'payout_disponivel': 1.75,
                                 'payout_fonte': 'deriv_proposal',
                                 'payout_usado': 1.75,
                                 'contrato_duration_s': 900,
                                 'contrato_tipo': 'forex',
                                 'divergencia': 0.0, 'divergente': False}}),
            ('forex_directional_hold', (b + 7200) * 1000, {
                'symbol': 'frxUSDJPY', 'decision_id': 3,
                'payout_sinal': {'payout_disponivel': 1.80,
                                 'payout_fonte': 'deriv_proposal',
                                 'payout_usado': 1.75,
                                 'contrato_duration_s': 900,
                                 'contrato_tipo': 'forex',
                                 'divergencia': 0.05, 'divergente': False}}),
            ('signal', b * 1000, {'symbol': 'frxEURUSD', 'signal_id': 1}),
            ('forex_directional_hold', b * 1000, {
                'symbol': 'frxEURUSD', 'decision_id': 1,
                'payout_sinal': {'payout_disponivel': None,
                                 'payout_usado': 1.75}}),
        ]
        conn.executemany(
            "INSERT INTO journal (kind, ts, payload) VALUES (?, ?, ?)",
            [(k, ts, json.dumps(p)) for k, ts, p in payloads])
        conn.commit()
        # checkpoint para o arquivo ser autocontido (sem -wal/-shm)
        conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        conn.execute('PRAGMA journal_mode=DELETE')
        conn.commit()
    finally:
        conn.close()
    return p
