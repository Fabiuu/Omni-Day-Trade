"""API readonly do ODT - endpoints de monitoramento e analise.

Endpoints:
- /continuo/status - status geral do sistema
- /continuo/medidor-acerto - medidor de acerto por segmento (par, hora, direcao, agente)
- /continuo/episodios - lista de episodios recentes
- /continuo/decisoes - lista de decisoes recentes
- /continuo/intents - lista de intents recentes

Endpoints sao read-only, fail-closed, sem efeitos colaterais.
"""
import os
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import fastapi
import uvicorn
from fastapi import HTTPException
from starlette.requests import Request

from engine.storage.medidor_acerto import get_medidor


def create_app(*, database_path=None, host_root=None):
    app = fastapi.FastAPI(
        title='Omni Day Trade DEMO, visualização somente leitura',
        docs_url=None,
        redoc_url=None,
        openapi_url=None
    )
    
    @app.get('/continuo/status')
    def status():
        # Status geral do sistema
        try:
            db = database_path if database_path is not None else os.getenv('OMNIDAYT_DB')
            if not db:
                raise HTTPException(503, 'Fonte de dados não configurada')
            # TODO: Implementar status geral
            return {
                'status': 'ok',
                'timestamp': datetime.now(timezone.utc).isoformat(),
                'database': db
            }
        except (sqlite3.Error, OSError, TypeError, KeyError):
            raise HTTPException(503, 'Status do sistema indisponível') from None
    
    @app.get('/continuo/medidor-acerto')
    def medidor_acerto():
        # Medidor de acerto por segmento (par, hora, direcao, agente)
        # Somente leitura, fail-closed, sem alteracao de fluxo
        try:
            db = database_path if database_path is not None else os.getenv('OMNIDAYT_DB')
            if not db:
                raise HTTPException(503, 'Fonte de dados não configurada')
            medidor = get_medidor(db)
            return medidor.ler_medidor()
        except (sqlite3.Error, OSError, TypeError, KeyError):
            raise HTTPException(503, 'Medidor de acerto indisponível') from None
    
    return app


app = create_app(database_path=str(Path.cwd() / 'data.db'))
