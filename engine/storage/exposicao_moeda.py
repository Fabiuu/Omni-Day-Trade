"""Item 16 (ordem registrada 03/12): exposicao por moeda com direcao. STUB TDD - sem logica ainda."""

FLAG_EXPOSICAO_MOEDA = 'ODT_FLAG_EXPOSICAO_MOEDA'

def verifica_exposicao_moeda(db_path: str, conta: str, symbol: str, direcao: str):
    """Verifica exposição por moeda com direção.
    
    Args:
        db_path: Caminho do banco de dados
        conta: Conta para verificar exposição
        symbol: Símbolo da moeda
        direcao: Direção da exposição ('long' ou 'short')
    
    Returns:
        Tuple[bool, str]: (True, "") se sem exposição, (False, mensagem) se com exposição
    """
    return (True, "")

def le_flag_exposicao_moeda(env=None):
    """Le flag de exposição por moeda (stub).
    
    Args:
        env: Ambiente (opcional, não implementado)
    
    Returns:
        bool: False (stub, implementação real virá depois)
    """
    return False
