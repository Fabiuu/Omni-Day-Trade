"""Rotas SOMENTE-LEITURA do runner CONTINUO (Driver 06:47, opcao B).

O runner continuo nao grava forex_directional_* no journal (Orchestrator
com conn=None); os registros reais sao cycle-log.jsonl + decisions.
Estas rotas expoem esses registros SEM sintetizar voto e SEM confundir
shadow/hipotetico com BUY. Falha de leitura = 503 honesto.

Montado por engine.api.painel_readonly.create_app junto das rotas do
ensaio; mesmas envs OMNIDAYT_DB e OMNIDAYT_FOREX_ROOT.
"""
import os
import sqlite3
import time

from fastapi import FastAPI, HTTPException

from engine.storage import continuo_status as _cont
from engine.storage.medidor_acerto import get_medidor


def create_app(*, database_path=None, host_root=None):
    app = FastAPI(title='Omni Day Trade CONTINUO, somente leitura',
                  docs_url=None, redoc_url=None, openapi_url=None)

    def _root():
        root = host_root if host_root is not None else os.getenv(
            'OMNIDAYT_FOREX_ROOT')
        if not root:
            raise HTTPException(503, 'Work do continuo nao configurado')
        return root

    def _db():
        db = database_path if database_path is not None else os.getenv(
            'OMNIDAYT_DB')
        if not db:
            raise HTTPException(503, 'DB do continuo nao configurado')
        return db

    @app.get('/continuo/status')
    def status(symbol: str = 'frxEURUSD'):
        try:
            return _cont.read_continuo_status(
                _root(), symbol=symbol, now_epoch=time.time())
        except ValueError as exc:
            if str(exc) == 'invalid_symbol':
                raise HTTPException(422, 'Ativo Forex invalido') from None
            raise HTTPException(503, 'Status do continuo indisponivel') from None
        except (sqlite3.Error, OSError, TypeError, KeyError):
            raise HTTPException(503, 'Status do continuo indisponivel') from None

    @app.get('/continuo/ciclos')
    def ciclos(limit: int = 50):
        try:
            return _cont.read_continuo_ciclos(_root(), limit=limit)
        except ValueError:
            raise HTTPException(422, 'Limite invalido') from None
        except (sqlite3.Error, OSError, TypeError, KeyError):
            raise HTTPException(503, 'Ciclos do continuo indisponiveis') from None

    @app.get('/continuo/pares-bloqueados')
    def pares_bloqueados():
        # issue 70 fatia 2b launcher (condicao do dono 20:32): quais
        # pares estao FORA do universo, com motivo e hora do bloqueio.
        try:
            return _cont.read_pares_bloqueados(
                _db(), work_root=_root(), now_epoch=time.time())
        except (sqlite3.Error, OSError, TypeError, KeyError, ValueError):
            raise HTTPException(
                503, 'Pares bloqueados indisponiveis') from None

    @app.get('/continuo/decisoes')
    def decisoes(limit: int = 50):
        try:
            return _cont.read_continuo_decisoes(_db(), limit=limit)
        except ValueError as exc:
            if str(exc) == 'invalid_limit':
                raise HTTPException(422, 'Limite invalido') from None
            raise HTTPException(503, 'Decisoes do continuo indisponiveis') from None
        except (sqlite3.Error, OSError, TypeError, KeyError):
            raise HTTPException(503, 'Decisoes do continuo indisponiveis') from None

    @app.get('/continuo/acerto-direcional')
    def acerto_direcional():
        # A5 (dono, 1o update): medidor de acerto DIRECIONAL visivel no
        # painel, SOMENTE LEITURA. Reusa as funcoes de
        # scripts/acerto_direcional.py (pacote7 2eed41bb) sem mover nem
        # duplicar codigo (C5); o AVISO ('nao prova vantagem') acompanha
        # TODA resposta. sqlite mode=ro; nunca escreve no banco.
        try:
            from scripts.acerto_direcional import (
                AVISO, _ro, avalia, carrega_sinais, le_cycle_log, relatorio)
            conn = _ro(_db())
            try:
                itens = avalia(conn, carrega_sinais(conn))
            finally:
                conn.close()
            rel = relatorio(itens)
            ciclo = os.path.join(_root(), 'cycle-log.jsonl')
            rel['cycle_log'] = (le_cycle_log(ciclo)
                                if os.path.exists(ciclo) else None)
            rel['aviso'] = AVISO
            return rel
        except (sqlite3.Error, OSError, TypeError, KeyError):
            raise HTTPException(503, 'Medidor de acerto indisponivel') from None

    @app.get('/continuo/medidor-acerto')
    def medidor_acerto():
        # Medidor de acerto por segmento (par, hora, direcao, agente).
        # Somente leitura, fail-closed, sem alteracao de fluxo.
        # item 2 (recortes par/hora/direcao/agente na leitura final;
        # reuso analysis.medicao, C5).
        try:
            from analysis.medicao import gerar_relatorio
            medidor = get_medidor(_db())
            saida = medidor.ler_medidor()
            saida['recortes'] = gerar_relatorio(_db())
            return saida
        except (sqlite3.Error, OSError, TypeError, KeyError, ValueError):
            raise HTTPException(503, 'Medidor de acerto indisponivel') from None

    return app


app = create_app()
