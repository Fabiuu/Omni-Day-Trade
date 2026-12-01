"""Loopback display API only. No app controller, broker, migrations or writers."""
import os
import sqlite3
import time
from fastapi import FastAPI, HTTPException
from engine.storage.forex_status import read_forex_status
from engine.storage.forex_demo_state import read_forex_demo_state


def create_app(*, database_path=None, host_root=None):
    app=FastAPI(title='Omni Day Trade DEMO, visualização somente leitura',docs_url=None,redoc_url=None,openapi_url=None)
    @app.get('/forex/status')
    def status(symbol: str='frxEURUSD'):
        db=database_path if database_path is not None else os.getenv('OMNIDAYT_DB')
        if not db:
            raise HTTPException(503,'Fonte de status não configurada')
        try:return read_forex_status(db,symbol=symbol,now_epoch=time.time())
        except ValueError as exc:
            if str(exc)=='invalid_symbol':raise HTTPException(422,'Ativo Forex inválido') from None
            raise HTTPException(503,'Status Forex indisponível') from None
        except (sqlite3.Error,OSError,TypeError,KeyError):
            raise HTTPException(503,'Status Forex indisponível') from None
    @app.get('/forex/history')
    def history():
        root=host_root if host_root is not None else os.getenv('OMNIDAYT_FOREX_ROOT')
        if not root:raise HTTPException(503,'Histórico Forex não configurado')
        try:return read_forex_demo_state(root,limit=50)
        except (ValueError,sqlite3.Error,OSError,TypeError,KeyError):
            raise HTTPException(503,'Histórico Forex indisponível') from None
    return app


app=create_app()
