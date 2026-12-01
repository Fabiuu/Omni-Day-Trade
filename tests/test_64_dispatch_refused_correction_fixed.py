"""Test para correção do dispatch_refused: final guard nega buy → resolved_no_buy

Reproduz o incidente real: frxEURCAD:1796132640:1796132700 com 
EvidenceBindingError('tokei_blocked') no bind_dispatch_evidence.
"""
import json
import sqlite3
import tempfile
import time
import hashlib
from pathlib import Path

def test_dispatch_refused_resolved_no_buy():
    """Caso: final guard nega buy → resolved_no_buy na mesma transação"""
    # Cria DB temporário
    with tempfile.NamedTemporaryFile(suffix='.sqlite', delete=False) as f:
        db_path = f.name
    
    try:
        # Inicializa schema básico (simplificado para teste)
        conn = sqlite3.connect(db_path, isolation_level=None)
        conn.execute('''
            CREATE TABLE IF NOT EXISTS forex_risk_sessions (
                id INTEGER PRIMARY KEY,
                pair_scopes_json TEXT NOT NULL
            )
        ''')
        conn.execute('''
            CREATE TABLE IF NOT EXISTS decisions (
                id INTEGER PRIMARY KEY,
                signal_id INTEGER,
                symbol TEXT,
                epoch INTEGER,
                direction TEXT,
                payout INTEGER,
                duration_s INTEGER,
                approved INTEGER,
                stake INTEGER
            )
        ''')
        conn.execute('''
            CREATE TABLE IF NOT EXISTS signals (
                id INTEGER PRIMARY KEY,
                symbol TEXT
            )
        ''')
        conn.execute('''
            CREATE TABLE IF NOT EXISTS order_intents (
                idempotency_key TEXT PRIMARY KEY,
                scope TEXT,
                decision_id INTEGER,
                proposal_id TEXT,
                ask_price INTEGER,
                created_ms INTEGER,
                state TEXT,
                contract_id INTEGER,
                order_id TEXT
            )
        ''')
        
        # Insere dados de teste (simulando o incidente real)
        now_ms = int(time.time() * 1000)
        conn.execute('INSERT INTO signals VALUES (1, "frxEURCAD")')
        conn.execute('INSERT INTO decisions VALUES (1, 1, "frxEURCAD", 1796132640, "CALL", 1, 900, 1, 1)')
        
        # Formato correto do scope com hash real (32 chars)
        symbol = 'frxEURCAD'
        pair_scopes = {symbol: 'dot-abc123def456ghi789jkl012mno345pqr:forex:frxEURCAD'}
        canonical = json.dumps(pair_scopes, sort_keys=True, separators=(',',':'))
        binding_hash = hashlib.sha256(canonical.encode()).hexdigest()[:32]
        scope = f'dot-{binding_hash}:forex:{symbol}'
        key = f'{scope}:decision:1'
        
        conn.execute('''
            INSERT INTO order_intents VALUES (
                ?, 
                ?, 
                1, 
                "test_proposal", 
                1, 
                ?, 
                "intent", 
                NULL, 
                NULL
            )
        ''', (key, scope, now_ms))
        conn.execute('INSERT INTO forex_risk_sessions VALUES (1, ?)', 
                    (canonical,))
        conn.commit()
        
        # Testa a correção: persist_demo_corte_no_buy deve funcionar
        from engine.application.forex_demo_dispatch_ledger import (
            ReservedDemoIntent, persist_demo_corte_no_buy
        )
        from engine.risk.forex_persistent_session import load_or_create_risk_context
        
        # Cria binding
        binding = ReservedDemoIntent(
            key=key,
            scope=scope, 
            proposal_id="test_proposal",
            symbol=symbol,
            decision_row=(1, 1, "frxEURCAD", 1796132640, "CALL", 1, 900, 1, 1),
            created_ms=now_ms
        )
        
        # Carrega context
        ctx = load_or_create_risk_context(
            conn, 
            pair_scopes=pair_scopes,
            now_ms=now_ms
        )
        
        # Executa a correção
        result = persist_demo_corte_no_buy(
            conn, 
            binding=binding, 
            context=ctx, 
            now_ms=now_ms
        )
        
        # Verifica resultado
        assert result is True, "persist_demo_corte_no_buy deve retornar True"
        
        # Verifica estado final
        row = conn.execute('SELECT state, contract_id FROM order_intents WHERE idempotency_key=?', 
                          (binding.key,)).fetchone()
        assert row == ('resolved_no_buy', None), f"Estado deve ser resolved_no_buy, got {row}"
        
        print("✓ Teste passou: dispatch_refused → resolved_no_buy")
        
    finally:
        conn.close()
        Path(db_path).unlink()

if __name__ == '__main__':
    test_dispatch_refused_resolved_no_buy()
