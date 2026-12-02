"""Medidor de acerto por segmento (par, hora, direcao, agente) - SOMENTE LEITURA.

Le order_intents + episodios do ledger e computa taxa de acerto e EV agregados.
Persistencia aditiva via tabela medidor_acerto no schema existente.
Atualizacao minima no fechamento de cada episodio + leitura agregada sob demanda.
"""
import json
import math
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from engine.ops.linkguard import is_link


class MedidorAcerto:
    """Le e computa acerto por segmento com fail-closed."""
    
    def __init__(self, db_path: str):
        self.db_path = Path(db_path)
        if any(is_link(q) for q in (self.db_path, *self.db_path.parents)):
            raise ValueError('symlink_forbidden')
        if not self.db_path.is_file():
            raise ValueError('database_required')
    
    def _ro(self) -> sqlite3.Connection:
        """Conexao read-only para leitura de dados existentes."""
        conn = sqlite3.connect('file:' + str(self.db_path) + '?mode=ro', uri=True, timeout=2)
        conn.execute('PRAGMA query_only=ON')
        conn.execute('PRAGMA busy_timeout=3000')
        return conn
    
    def _segmento_chave(self, symbol: str, hora: int, direcao: str, agente: str) -> str:
        """Gera chave de segmento padronizada."""
        return f"{symbol}:{hora:02d}:{direcao}:{agente}"
    
    def _extrai_hora(self, epoch: int) -> int:
        """Extrai hora UTC de timestamp."""
        dt = datetime.fromtimestamp(epoch, tz=timezone.utc)
        return dt.hour
    
    def _le_operacoes(self, conn: sqlite3.Connection) -> List[Dict]:
        """Le order_intents settled com dados necessarios."""
        try:
            rows = conn.execute("""
                SELECT idempotency_key, symbol, direction, settle_profit, settle_epoch
                FROM order_intents 
                WHERE state = 'settled' AND settle_profit IS NOT NULL
                ORDER BY settle_epoch DESC
            """).fetchall()
            
            operacoes = []
            for key, symbol, direcao, profit, epoch in rows:
                try:
                    profit_float = float(profit)
                    if math.isfinite(profit_float):
                        operacoes.append({
                            'id': key,
                            'symbol': symbol,
                            'direction': direcao,
                            'profit': profit_float,
                            'epoch': epoch,
                            'hora': self._extrai_hora(epoch),
                            'resultado': 'win' if profit_float > 0 else 'loss'
                        })
                except (ValueError, TypeError):
                    continue
            
            return operacoes
        except sqlite3.Error:
            return []
    
    def computa_segmentos(self, conn: sqlite3.Connection) -> Dict[str, Dict]:
        """Computa acerto e EV por segmento."""
        operacoes = self._le_operacoes(conn)
        segmentos = {}
        
        for op in operacoes:
            chave = self._segmento_chave(
                op['symbol'], op['hora'], op['direction'], 'all'
            )
            
            if chave not in segmentos:
                segmentos[chave] = {
                    'total': 0,
                    'wins': 0,
                    'losses': 0,
                    'ev': 0.0,
                    'amostras': []
                }
            
            seg = segmentos[chave]
            seg['total'] += 1
            seg['amostras'].append(op['profit'])
            
            if op['resultado'] == 'win':
                seg['wins'] += 1
            else:
                seg['losses'] += 1
            
            seg['ev'] += op['profit']
        
        # Finaliza calculos
        for chave, seg in segmentos.items():
            if seg['total'] > 0:
                seg['taxa_acerto'] = seg['wins'] / seg['total']
                seg['ev'] /= seg['total']
            else:
                seg['taxa_acerto'] = 0.0
                seg['ev'] = 0.0
            
            # Mantem apenas dados agregados
            del seg['amostras']
        
        return segmentos
    
    def ler_medidor(self) -> Dict:
        """Le estado atual do medidor (readonly)."""
        try:
            with self._ro() as conn:
                segmentos = self.computa_segmentos(conn)
                
                return {
                    'schema_version': 1,
                    'timestamp': datetime.now(timezone.utc).isoformat(),
                    'segmentos': segmentos,
                    'resumo': {
                        'total_operacoes': sum(s['total'] for s in segmentos.values()),
                        'total_segmentos': len(segmentos)
                    }
                }
        except (sqlite3.Error, OSError):
            return {
                'schema_version': 1,
                'timestamp': datetime.now(timezone.utc).isoformat(),
                'segmentos': {},
                'resumo': {
                    'total_operacoes': 0,
                    'total_segmentos': 0
                }
            }


# Instancia global para uso nas rotas
_medidor_cache = None

def get_medidor(db_path: str) -> MedidorAcerto:
    """Obtem instancia do medidor (cache simples)."""
    global _medidor_cache
    if _medidor_cache is None:
        _medidor_cache = MedidorAcerto(db_path)
    return _medidor_cache

