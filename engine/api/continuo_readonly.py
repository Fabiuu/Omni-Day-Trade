"""API readonly do ODT - endpoints de monitoramento e analise.

Endpoints:
- /continuo/status - status geral do sistema
- /continuo/medidor-acerto - medidor de acerto por segmento (par, hora, direcao, agente)
- /continuo/episodios - lista de episodios recentes
- /continuo/decisoes - lista de decisoes recentes
- /continuo/intents - lista de intents recentes

Endpoints sao read-only, fail-closed, sem efeitos colaterais.
"""
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import fastapi
import uvicorn
from fastapi import HTTPException
from starlette.requests import Request

from engine.api.continuo_readonly import create_app, _db
from engine.storage.medidor_acerto import get_medidor

app = create_app()

@app.get('/continuo/medidor-acerto')
def medidor_acerto():
    # Medidor de acerto por segmento (par, hora, direcao, agente)
    # Somente leitura, fail-closed, sem alteracao de fluxo
    try:
        medidor = get_medidor(_db())
        return medidor.ler_medidor()
    except (sqlite3.Error, OSError, TypeError, KeyError):
        raise HTTPException(503, 'Medidor de acerto indisponivel') from None
