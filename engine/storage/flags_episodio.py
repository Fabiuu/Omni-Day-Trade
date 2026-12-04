"""Framework de flags ODT_FLAG por episodio - SOMENTE LEITURA.

Leitura de flags por episodio (env ODT_FLAG_*), default LIGADA quando ausente,
valor invalido = RECUSA o episodio (fail-closed, log com motivo).
Flags registradas por episodio (persistir quais flags estavam ativas em cada
episodio, para o medidor segmentar). Flags NAO mudam comportamento ainda: so registram.
"""
import logging
import os
import re
import sqlite3
import time
from pathlib import Path
from typing import Dict, Optional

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
    'ODT_FLAG_EXPOSICAO_MOEDA',
    'ODT_FLAG_STREAK_STAKE',
}

# EXCECAO aprovada (05:52:36, ordem registrada 03/12): flags que mexem em
# decisao/dinheiro nascem DESLIGADAS, nao LIGADAS. Valor invalido segue
# RECUSANDO o episodio (a regra do framework nao muda).
FLAGS_DEFAULT_DESLIGADA = {
    'ODT_FLAG_EXPOSICAO_MOEDA',
    'ODT_FLAG_STREAK_STAKE',
}


class FlagsEpisodio:
    """Gerencia flags por episodio com fail-closed."""
    
    def __init__(self, work_root: str, db_path: Optional[str] = None):
        self.work_root = Path(work_root)
        if any(is_link(q) for q in (self.work_root, *self.work_root.parents)):
            raise ValueError('symlink_forbidden')
        # None = so log (comportamento anterior). Com db_path, grava em episodio_flags.
        self.db_path = db_path
    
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
        """Registra flags ativas por episodio.

        Sem db_path: so log. Com db_path: grava em episodio_flags (tabela criada
        pela migracao v2; NUNCA cria em runtime). Fail-closed: banco inexistente,
        tabela ausente, erro de escrita ou flags divergentes do ja registrado para
        o mesmo episodio => ValueError (o episodio e recusado).
        """
        logger.info(f"Flags para episodio {episodio_id}: {flags}")
        if self.db_path is None:
            return
        if not isinstance(episodio_id, str) or not episodio_id:
            raise ValueError('flags_episodio_id_invalido')
        agora = int(time.time() * 1000)
        conn = None
        try:
            uri = Path(self.db_path).resolve().as_uri() + '?mode=rw'
            conn = sqlite3.connect(uri, uri=True, timeout=30, isolation_level=None)
            existe = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='episodio_flags'"
            ).fetchone()
            if not existe:
                raise ValueError('episodio_flags_ausente_rode_a_migracao')
            conn.execute('BEGIN IMMEDIATE')
            try:
                atuais = dict(conn.execute(
                    'SELECT flag, ativa FROM episodio_flags WHERE episodio_id = ?',
                    (episodio_id,)).fetchall())
                novos = {k: int(bool(v)) for k, v in flags.items()}
                if atuais:
                    if atuais != novos:
                        raise ValueError('flags_episodio_divergentes')
                else:
                    conn.executemany(
                        'INSERT INTO episodio_flags (episodio_id, flag, ativa, ts_ms) VALUES (?, ?, ?, ?)',
                        [(episodio_id, k, v, agora) for k, v in sorted(novos.items())])
                conn.execute('COMMIT')
            except BaseException:
                conn.execute('ROLLBACK')
                raise
        except ValueError:
            raise
        except Exception as exc:
            logger.error(f"Flags do episodio {episodio_id} nao gravadas: {exc}")
            raise ValueError('flags_episodio_nao_gravadas') from exc
        finally:
            if conn is not None:
                conn.close()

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
        """Flags padrao: LIGADAS quando ausente, exceto as da excecao
        FLAGS_DEFAULT_DESLIGADA (aprovada 05:52:36): nascem DESLIGADAS."""
        default_flags = {}
        for flag in FLAGS_VALIDAS:
            default_flags[flag] = flag not in FLAGS_DEFAULT_DESLIGADA
        return default_flags


# Instancia global para uso
_flags_cache = None

def get_flags_episodio(work_root: str) -> FlagsEpisodio:
    """Obtem instancia do gerenciador de flags."""
    global _flags_cache
    if _flags_cache is None:
        _flags_cache = FlagsEpisodio(work_root)
    return _flags_cache

