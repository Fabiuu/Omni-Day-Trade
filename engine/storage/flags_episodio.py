"""Framework de flags ODT_FLAG por episodio - SOMENTE LEITURA.

Leitura de flags por episodio (env ODT_FLAG_*), default LIGADA quando ausente,
valor invalido = RECUSA o episodio (fail-closed, log com motivo).
Flags registradas por episodio (persistir quais flags estavam ativas em cada
episodio, para o medidor segmentar). Flags NAO mudam comportamento ainda: so registram.
"""
import logging
import os
import re
from pathlib import Path
from typing import Dict

from engine.ops.linkguard import is_link

logger = logging.getLogger(__name__)

# Padrao de nome de flag ODT_FLAG_*
FLAG_PATTERN = re.compile(r'^ODT_FLAG_[A-Z0-9_]+$')

# Flags validas conhecidas, com o prefixo completo ODT_FLAG_ (pode ser expandido)
FLAGS_VALIDAS = {
    'ODT_FLAG_ENABLE_TOKEI_GATE',
    'ODT_FLAG_ENABLE_ATLAS_ADJUSTMENT',
    'ODT_FLAG_ENABLE_QUORUM_CHECK',
    'ODT_FLAG_ENABLE_PROFIT_FLOOR',
    'ODT_FLAG_ENABLE_RISK_MANAGEMENT',
}


class FlagsEpisodio:
    """Gerencia flags por episodio com fail-closed."""
    
    def __init__(self, work_root: str):
        self.work_root = Path(work_root)
        if any(is_link(q) for q in (self.work_root, *self.work_root.parents)):
            raise ValueError('symlink_forbidden')
    
    def _le_flags_env(self) -> Dict[str, bool]:
        """Le flags de variaveis de ambiente."""
        flags = {}
        for key, value in os.environ.items():
            if FLAG_PATTERN.match(key):
                try:
                    # Valida booleano com fail-closed
                    if value.lower() in ('true', '1', 'yes', 'on'):
                        flags[key] = True
                    elif value.lower() in ('false', '0', 'no', 'off'):
                        flags[key] = False
                    else:
                        # Valor invalido = fail-closed
                        logger.warning(f"Flag {key} valor invalido '{value}', recusando episodio")
                        raise ValueError(f"flag_invalida_{key}")
                except ValueError:
                    raise
                except Exception as e:
                    logger.warning(f"Erro processando flag {key}: {e}")
                    raise ValueError(f"flag_erro_{key}")
        return flags
    
    def _registra_flags_episodio(self, flags: Dict[str, bool], episodio_id: str):
        """Registra flags ativas por episodio (persistencia futura)."""
        # Placeholder para persistencia - atualmente apenas log
        logger.info(f"Flags para episodio {episodio_id}: {flags}")
        
        # Futuro: gravar em tabela episodio_flags no banco
        # Por enquanto, apenas validacao e log
    
    def valida_flags_episodio(self, episodio_id: str) -> Dict[str, bool]:
        """
        Valida flags para episodio.
        
        Returns:
            Dict[str, bool]: Flags validas e seus valores
            
        Raises:
            ValueError: Se flags invalidas forem detectadas (fail-closed)
        """
        try:
            flags_env = self._le_flags_env()
            
            # Valida flags conhecidas
            for flag_name in flags_env.keys():
                if flag_name not in FLAGS_VALIDAS:
                    logger.warning(f"Flag desconhecida {flag_name}, recusando episodio")
                    raise ValueError(f"flag_desconhecida_{flag_name}")
            
            # Default LIGADA para ausentes; env sobrescreve
            flags = self.flags_default()
            flags.update(flags_env)
            
            # Registra para medidor
            self._registra_flags_episodio(flags, episodio_id)
            
            return flags
            
        except Exception as e:
            logger.error(f"Falha validacao flags episodio {episodio_id}: {e}")
            raise
    
    def flags_default(self) -> Dict[str, bool]:
        """Flags padrao (todas LIGADAS quando ausente)."""
        default_flags = {}
        for flag in FLAGS_VALIDAS:
            # Se flag nao existe no env, default = True
            default_flags[flag] = True
        return default_flags


# Instancia global para uso
_flags_cache = None

def get_flags_episodio(work_root: str) -> FlagsEpisodio:
    """Obtem instancia do gerenciador de flags."""
    global _flags_cache
    if _flags_cache is None:
        _flags_cache = FlagsEpisodio(work_root)
    return _flags_cache

