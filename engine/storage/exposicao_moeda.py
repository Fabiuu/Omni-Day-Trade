"""Item 16 (ordem registrada 03/12): exposicao por moeda com direcao."""

import logging
import os
import sqlite3
from pathlib import Path
from urllib.parse import quote

from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112

FLAG_EXPOSICAO_MOEDA = 'ODT_FLAG_EXPOSICAO_MOEDA'

logger = logging.getLogger(__name__)


def _abre_ro(db_path):
    """Abre o banco em modo somente-leitura (mesma via da leitura do
    reconnect)."""
    conn = sqlite3.connect(
        'file:' + quote(str(Path(db_path).resolve())) + '?mode=ro',
        uri=True, timeout=0.5
    )
    conn.execute('PRAGMA query_only=ON')
    return conn


def _mapa_exposicao(conn, conta, incluir_intent=False, excluir=None):
    """Exposicao liquida por moeda a partir das ordens abertas.

    Conta apenas ordens abertas (bought_unrecorded, bought), por conta
    (DEMO e REAL nunca se somam). CALL soma +1 na base e -1 na cotada;
    PUT inverte. Devolve so moedas com exposicao != 0 (zero nao bloqueia
    nada e nao aparece na tela).
    """
    rows = conn.execute(
        ('SELECT i.contract_id, s.symbol, d.direction, i.state '
         'FROM order_intents i '
         'JOIN decisions d ON d.id=i.decision_id '
         'JOIN signals s ON s.id=d.signal_id '
         'WHERE i.state IN (\'bought_unrecorded\',\'bought\'%s) '
         'AND d.conta=? AND s.conta=?') % (',\'intent\'' if incluir_intent else ''),
        (conta, conta)
    ).fetchall()

    exposicao = {}
    for _contract_id, existing_symbol, existing_direction, existing_state in rows:
        if excluir and existing_state in ('bought','bought_unrecorded') and (existing_symbol, existing_direction) == excluir:
            continue  # empilha mesma direcao no mesmo par
        if existing_symbol not in FOREX_UNIVERSE_20261112:
            continue  # Ignora symbols fora do universo
        if len(existing_symbol) != 9 or not existing_symbol.startswith('frx'):
            continue  # Ignora formato invalido
        ex_base = existing_symbol[3:6]
        ex_cotada = existing_symbol[6:9]
        if existing_direction == 'CALL':
            exposicao[ex_base] = exposicao.get(ex_base, 0) + 1
            exposicao[ex_cotada] = exposicao.get(ex_cotada, 0) - 1
        elif existing_direction == 'PUT':
            exposicao[ex_base] = exposicao.get(ex_base, 0) - 1
            exposicao[ex_cotada] = exposicao.get(ex_cotada, 0) + 1
    return {moeda: valor for moeda, valor in exposicao.items() if valor != 0}


def exposicao_atual(db_path, conta):
    """Leitura da exposicao por moeda (para a tela do painel e o relay).

    Args:
        db_path: Caminho do banco de dados
        conta: Conta para verificar exposicao

    Returns:
        dict {moeda: exposicao liquida} com so moedas != 0, ou None se a
        leitura falhar (o relay publica None e o painel mostra 'sem
        dados', nunca inventa numero).
    """
    conn = None
    try:
        conn = _abre_ro(db_path)
        return _mapa_exposicao(conn, conta)
    except sqlite3.Error as e:
        logger.error(f"Erro lendo exposição moeda: {e}")
        return None
    except Exception as e:
        logger.error(f"Erro inesperado exposição moeda: {e}")
        return None
    finally:
        if conn is not None:
            conn.close()


def verifica_exposicao_moeda(db_path: str, conta: str, symbol: str, direcao: str, incluir_intent: bool = False):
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
    
    # Conexão read-only com PRAGMA query_only=ON; o mapa vem do helper
    # compartilhado com exposicao_atual (uma so via de leitura).
    conn = None
    try:
        conn = _abre_ro(db_path)
        if incluir_intent:
            conn.execute('BEGIN')  # Mesma leitura para abertas e pendentes.
        exposicao = _mapa_exposicao(conn, conta, incluir_intent, excluir=(symbol, direcao))
        abertas = (
            _mapa_exposicao(conn, conta, excluir=(symbol, direcao))
            if incluir_intent and (base not in exposicao or cotada not in exposicao)
            else {}
        )

        # Uma moeda ja exposta aceita reducao parcial ou zeragem, mas
        # nao aumento nem inversao. Uma moeda sem exposicao nao bloqueia.
        for moeda, delta in ((base, delta_base), (cotada, delta_cotada)):
            saldo = exposicao.get(moeda, 0)
            if saldo and (saldo * delta > 0 or saldo * (saldo + delta) < 0):
                return (False, 'exposicao_moeda')
            # Uma reserva que ja zera a posicao comprada nao deixa a
            # proxima reserva inverter o lado original da moeda.
            if not saldo and abertas.get(moeda, 0) * delta < 0:
                return (False, 'exposicao_moeda')

        return (True, None)

    except sqlite3.Error as e:
        logger.error(f"Erro lendo exposição moeda: {e}")
        return (False, f"falha_leitura:{str(e)}")
    except Exception as e:
        logger.error(f"Erro inesperado exposição moeda: {e}")
        return (False, f"falha_inesperada:{str(e)}")
    finally:
        if conn is not None:
            conn.close()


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
