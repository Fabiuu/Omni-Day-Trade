"""Medidor de acerto por segmento (par, hora, direcao, agente) - SOMENTE LEITURA.

Le order_intents + episodios do ledger e computa taxa de acerto e EV agregados.
Persistencia aditiva via tabela medidor_acerto no schema existente.
Atualizacao minima no fechamento de cada episodio + leitura agregada sob demanda.
"""
import math
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from engine.ops.linkguard import is_link

# Tabela propria do medidor (nao faz parte do schema vivo do omni.db).
# Fonte unica: usada na persistencia e nas fixtures de teste.
MEDIDOR_ACERTOS_DDL = """CREATE TABLE IF NOT EXISTS medidor_acertos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    par TEXT NOT NULL,
    hora INTEGER NOT NULL,
    direcao TEXT NOT NULL,
    agente TEXT NOT NULL,
    acertos INTEGER NOT NULL,
    erros INTEGER NOT NULL,
    ev_total REAL NOT NULL,
    ev_agregado REAL NOT NULL,
    episodio_id TEXT NOT NULL,
    origem TEXT NOT NULL DEFAULT 'real',
    created_at INTEGER NOT NULL
)"""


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
    
    def _segmento_chave(self, symbol: str, hora: int, direcao: str, agente: str, origem: str) -> str:
        """Gera chave de segmento padronizada. Origem SEMPRE separa paper
        de execucao real: acerto de papel nunca se mistura com real."""
        return f"{symbol}:{hora:02d}:{direcao}:{agente}:{origem}"
    
    def _extrai_hora(self, epoch: int) -> int:
        """Extrai hora UTC de timestamp."""
        dt = datetime.fromtimestamp(epoch, tz=timezone.utc)
        return dt.hour
    
    def _le_operacoes(self, conn: sqlite3.Connection) -> List[Dict]:
        """Le order_intents settled com dados necessarios."""
        try:
            # Tabelas do caminho REAL podem faltar num banco so-DEMO:
            # falha aqui NAO pode impedir a leitura da fonte paper abaixo.
            try:
                rows = conn.execute("""
                    SELECT oi.idempotency_key, s.symbol, d.direction, oi.settle_profit, oi.settle_epoch
                    FROM order_intents oi
                    JOIN decisions d ON d.id = oi.decision_id
                    JOIN signals s ON s.id = d.signal_id
                    WHERE oi.state = 'settled' AND oi.settle_profit IS NOT NULL
                    ORDER BY oi.settle_epoch DESC
                """).fetchall()
            except sqlite3.Error:
                rows = []
            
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
                            'resultado': 'win' if profit_float > 0 else 'loss',
                            'origem': 'real'
                        })
                except (ValueError, TypeError):
                    continue
            
            # Fonte DEMO aditiva (item A, medidor ON desde o inicio):
            # paper_positions resolvidas viram operacoes com proxy de lucro
            # em stake=1 na convencao TOTAL: win = payout-1, loss = -1.
            # Tabela ausente (banco sem paper) => so order_intents, sem erro.
            try:
                rows_p = conn.execute(
                    "SELECT position_id, symbol, direction, payout, outcome, exit_ts"
                    " FROM paper_positions WHERE status='resolved'"
                    " AND outcome IN ('win','loss') AND exit_ts IS NOT NULL"
                ).fetchall()
            except sqlite3.Error:
                rows_p = []
            for pid, symbol, direcao, payout, outcome, epoch in rows_p:
                try:
                    payout_f = float(payout)
                    epoch_i = int(epoch)
                except (ValueError, TypeError):
                    continue
                if not math.isfinite(payout_f) or payout_f <= 1.0:
                    continue
                profit = (payout_f - 1.0) if outcome == 'win' else -1.0
                operacoes.append({
                    'id': pid,
                    'symbol': symbol,
                    'direction': direcao,
                    'profit': profit,
                    'epoch': epoch_i,
                    'hora': self._extrai_hora(epoch_i),
                    'resultado': 'win' if outcome == 'win' else 'loss',
                    'origem': 'paper'
                })

            return operacoes
        except sqlite3.Error:
            return []
    
    def computa_segmentos(self, conn: sqlite3.Connection) -> Dict[str, Dict]:
        """Computa acerto e EV por segmento."""
        operacoes = self._le_operacoes(conn)
        segmentos = {}
        
        for op in operacoes:
            chave = self._segmento_chave(
                op['symbol'], op['hora'], op['direction'], 'all',
                op.get('origem', 'real')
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
    
    def computar_acertos_episodio(self, episodio_id: str):
        """Computa acertos para um episodio especifico e armazena na tabela medidor_acertos."""
        try:
            # Conexao de escrita para persistir os resultados
            conn = sqlite3.connect(str(self.db_path), timeout=2)
            conn.execute('PRAGMA journal_mode=WAL')
            # Tabela propria do medidor (nao existe no schema vivo): cria se faltar
            conn.execute(MEDIDOR_ACERTOS_DDL)
            # Migracao aditiva: tabela antiga sem coluna origem ganha a coluna
            # (default 'real': historico pre-separacao veio de order_intents).
            cols = {r[1] for r in conn.execute(
                "PRAGMA table_info(medidor_acertos)").fetchall()}
            if 'origem' not in cols:
                conn.execute(
                    "ALTER TABLE medidor_acertos ADD COLUMN origem TEXT"
                    " NOT NULL DEFAULT 'real'")
            
            # Computa segmentos
            segmentos = self.computa_segmentos(conn)
            
            # Limpa dados antigos para este episodio
            conn.execute('DELETE FROM medidor_acertos WHERE episodio_id = ?', (episodio_id,))
            
            # Insere novos dados agregados
            for chave, dados in segmentos.items():
                symbol, hora, direcao, agente, origem = chave.split(':')
                hora_int = int(hora)
                
                conn.execute('''
                    INSERT INTO medidor_acertos 
                    (par, hora, direcao, agente, acertos, erros, ev_total, ev_agregado, episodio_id, origem, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''', (
                    symbol, hora_int, direcao, agente,
                    dados['wins'], dados['losses'], dados['ev'], dados['ev'],
                    episodio_id, origem, int(time.time() * 1000)
                ))
            
            conn.commit()
            conn.close()
            
        except (sqlite3.Error, OSError):
            # Fail-closed: nao lanca excecao, apenas ignora
            pass
    
    def obter_agregados_por_segmento(self, par: Optional[str] = None, hora: Optional[int] = None, direcao: Optional[str] = None):
        """Obtem agregados por segmento, opcionalmente filtrados."""
        try:
            with self._ro() as conn:
                query = 'SELECT par, hora, direcao, agente, acertos, erros, ev_total, ev_agregado, origem FROM medidor_acertos WHERE 1=1'
                params = []
                
                if par:
                    query += ' AND par = ?'
                    params.append(par)
                if hora is not None:
                    query += ' AND hora = ?'
                    params.append(hora)
                if direcao:
                    query += ' AND direcao = ?'
                    params.append(direcao)
                
                query += ' ORDER BY par, hora, direcao'
                
                rows = conn.execute(query, params).fetchall()
                
                resultados = []
                for row in rows:
                    resultados.append({
                        'par': row[0],
                        'hora': row[1],
                        'direcao': row[2],
                        'agente': row[3],
                        'acertos': row[4],
                        'erros': row[5],
                        'ev_total': row[6],
                        'ev_agregado': row[7],
                        'origem': row[8] if len(row) > 8 else 'real'
                    })
                
                return resultados
                
        except (sqlite3.Error, OSError):
            return []
    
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
