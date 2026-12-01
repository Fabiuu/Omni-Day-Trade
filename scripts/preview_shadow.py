"""Local synthetic UI preview using real API routes and a disposable database."""
import argparse
import json
import tempfile
import time
from pathlib import Path

from fastapi.middleware.cors import CORSMiddleware
from fastapi import HTTPException
import importlib.util
import sys
import uuid
# Direct script execution must resolve the local package without PYTHONPATH.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.api import main as api_source
from engine.storage.db import connect, log_journal, set_engine_state


def create_preview():
    name = '_omnidayt_preview_' + uuid.uuid4().hex
    spec = importlib.util.spec_from_file_location(name, api_source.__file__)
    api = importlib.util.module_from_spec(spec)
    sys.modules[name] = api
    spec.loader.exec_module(api)
    temporary = tempfile.TemporaryDirectory(prefix='omnidayt-preview-')
    path = Path(temporary.name) / 'synthetic.db'
    api.DB_PATH = str(path)
    db = connect(str(path))
    set_engine_state(db, 'running', '0')
    now = int(time.time())
    dashboard = [
        dict(type='pivot_high', epoch_start=now-600, epoch_end=now-600, price=102, extra={}),
        dict(type='pivot_low', epoch_start=now-480, epoch_end=now-480, price=98, extra={}),
        dict(type='pivot_high', epoch_start=now-240, epoch_end=now-240, price=104, extra={}),
        dict(type='fvg_bullish', epoch_start=now-420, epoch_end=now-180, price=100, extra={'top':101,'bottom':99,'filled':False}),
        dict(type='bos_up', epoch_start=now-120, epoch_end=now-120, price=103, extra={}),
    ]
    log_journal(db, 'dl_structure', dict(symbol='R_100', epoch=now, pivots_count=3,
        fvgs_count=1, breaks_count=1, dashboard=dashboard, synthetic=True))
    log_journal(db, 'dl_confidence', dict(decision_id='SYNTHETIC-UI-PREVIEW', domain='binary',
        score=62, calibrated=False, componentes={'estrutura':0.6,'evidencia':0.2},
        razoes=['Dados sintéticos para testar a interface. Não é resultado de trading.',
                'Sem amostra validada. Não calibrado.'], synthetic=True))
    db.close()
    api.runtime['running'] = False
    api.app.add_middleware(CORSMiddleware, allow_origins=['http://127.0.0.1:3000','http://localhost:3000'],
                           allow_methods=['GET'], allow_headers=['*'])
    @api.app.middleware('http')
    async def readonly(request, call_next):
        if request.method not in {'GET','HEAD','OPTIONS'}:
            from fastapi.responses import JSONResponse
            return JSONResponse({'detail':'SYNTHETIC/DEMO preview is read-only'},status_code=403)
        return await call_next(request)
    @api.app.get('/preview-meta')
    def meta():
        return {'synthetic': True, 'label':'PRÉVIA SINTÉTICA / DEMO', 'read_only': True}
    api.app.state.preview_directory = temporary
    return api.app


if __name__ == '__main__':
    import uvicorn
    uvicorn.run(create_preview(), host='127.0.0.1', port=8000)
