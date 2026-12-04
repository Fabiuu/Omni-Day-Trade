"""Item 16 (ordem registrada 03/12): exposicao por moeda com direcao."""

import logging
import os
import sqlite3
from pathlib import Path
from urllib.parse import quote

from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112

FLAG_EXPOSICAO_MOEDA = 'ODT_FLAG_EXPOSICAO_MOEDA'

logger = logging.getLogger(__name__)


def verifica_exposicao_moeda(db_path: str, conta: str, symbol: str, direcao: str):
    """Verifica exposição por moeda com direção.
    
    Args:
        db_path: Caminho do banco de dados
        conta: Conta para verificar exposição
        symbol: Símbolo da moeda
        direcao: Direção da exposição ('CALL' ou 'PUT')
    
    Returns:
        Tuple[bool, str]: (True, None) se sem exposição, (False, mensagem) se com exposição
    """
    # Valida symbol contra o universo
    if symbol not in FOREX_UNIVERSE_20261112:
        return (False, f"symbol_fora_universo:{symbol}")
    
    # Extrai moedas do symbol
    if len(symbol) != 9 or not symbol.startswith('frx'):
        return (False, f"symbol_formato_invalido:{symbol}")
    
    base = symbol[3:6]  # Ex: EUR de frxEURUSD
    cotada = symbol[6:9]  # Ex: USD de frxEURUSD
    
    # Mapeia direção para efeito nas moedas
    if direcao == 'CALL':
        delta_base = +1   # Ganha base
        delta_cotada = -1  # Perde cotada
    elif direcao == 'PUT':
        delta_base = -1   # Perde base
        delta_cotada = +1  # Ganha cotada
    else:
        return (False, f"direcao_invalida:{direcao}")
    
    # Conexão read-only com PRAGMA query_only=ON
    try:
        conn = sqlite3.connect(
            'file:' + quote(str(Path(db_path).resolve())) + '?mode=ro', 
            uri=True, timeout=0.5
        )
        conn.execute('PRAGMA query_only=ON')
        
        # Leitura das ordens abertas - CORRIGIDO: filtrar por conta e usar d.direction
        rows = conn.execute(
            'SELECT i.contract_id, s.symbol, d.direction '
            'FROM order_intents i '
            'JOIN decisions d ON d.id=i.decision_id '
            'JOIN signals s ON s.id=d.signal_id '
            'WHERE i.state IN (\'bought_unrecorded\',\'bought\') '
            'AND d.conta=? AND s.conta=?',
            (conta, conta)
        ).fetchall()
        
        # Calcula exposição líquida por moeda (apenas ordens abertas)
        exposicao = {}
        for row in rows:
            contract_id, existing_symbol, existing_direction = row
            
            # Valida symbol existente
            if existing_symbol not in FOREX_UNIVERSE_20261112:
                continue  # Ignora symbols fora do universo
            
            # Extrai moedas
            if len(existing_symbol) != 9 or not existing_symbol.startswith('frx'):
                continue  # Ignora formato inválido
            
            ex_base = existing_symbol[3:6]
            ex_cotada = existing_symbol[6:9]
            
            # Calcula efeito da ordem existente
            if existing_direction == 'CALL':
                exposicao[ex_base] = exposicao.get(ex_base, 0) + 1
                exposicao[ex_cotada] = exposicao.get(ex_cotada, 0) - 1
            elif existing_direction == 'PUT':
                exposicao[ex_base] = exposicao.get(ex_base, 0) - 1
                exposicao[ex_cotada] = exposicao.get(ex_cotada, 0) + 1
        
        # Verifica conflito com a nova ordem
        # Bloqueia apenas se a nova ordem criaria exposição != 0 em moeda que já tem exposição != 0
        # Se a moeda não tem exposição atual, não bloqueia (mesmo que crie exposição)
        if base in exposicao and exposicao[base] != 0:
            if exposicao[base] + delta_base != 0:
                return (False, 'exposicao_moeda')
        
        if cotada in exposicao and exposicao[cotada] != 0:
            if exposicao[cotada] + delta_cotada != 0:
                return (False, 'exposicao_moeda')
        
        conn.close()
        return (True, None)
        
    except sqlite3.Error as e:
        logger.error(f"Erro lendo exposição moeda: {e}")
        return (False, f"falha_leitura:{str(e)}")
    except Exception as e:
        logger.error(f"Erro inesperado exposição moeda: {e}")
        return (False, f"falha_inesperada:{str(e)}")


def le_flag_exposicao_moeda(env=None):
    """Le flag de exposição por moeda.
    
    Args:
        env: Ambiente (opcional, não implementado)
    
    Returns:
        bool: False (DESLIGADA por padrão, exceção ao framework)
    
    Raises:
        ValueError: Valor inválido da flag
    """
    environ = os.environ if env is None else env
    bruto = environ.get(FLAG_EXPOSICAO_MOEDA)
    if bruto is None:
        return False
    valor = str(bruto).strip().lower()
    if valor in ('1', 'true', 'yes', 'on'):
        return True
    if valor in ('0', 'false', 'no', 'off'):
        return False
    raise ValueError('flag_invalida_%s=%r' % (FLAG_EXPOSICAO_MOEDA, bruto))
