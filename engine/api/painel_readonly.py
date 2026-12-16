"""API SOMENTE-LEITURA do painel para ensaios (Driver 05:12, bloqueio 2).

Serve as MESMAS formas GET de engine.api.main + engine.api.forex_readonly
contra o DB/work DO ENSAIO (nunca banco sintetico, nunca producao),
sem NENHUMA rota de escrita ou controle (sem POST /start, /stop etc.).

Diferencas duras para a API de producao (main.py):
- conexao sqlite em mode=ro (URI) + busy_timeout: NUNCA escreve no DB,
  NUNCA aplica schema/migracao (connect() de storage.db faria ambos);
- nenhuma rota POST existe neste app (metodo errado = 404/405);
- /preview-meta responde synthetic=false: o ensaio usa o DB real do
  trial DEMO, nao o gerador sintetico de scripts/preview_shadow.py;
- conexao ro POR REQUISICAO via override de contexto (contextvars em
  main._db, v22n f9f, Driver 05:32): NENHUM global mutavel -
  requisicoes paralelas do painel tem cada uma a sua conexao ro e
  o connect() RW de producao nunca roda durante o override; o
  reset por token restaura o contexto exato ao fim da chamada
  (suite de testes e API de producao intactas).

Uso (filho do launcher canonico ops/painel/iniciar-painel.ps1):
  python -m uvicorn engine.api.painel_readonly:create_app --factory \
    --host 127.0.0.1 --port <porta>
com OMNIDAYT_DB=<sqlite do ensaio> e OMNIDAYT_FOREX_ROOT=<work do ensaio>.
"""
from __future__ import annotations

import inspect
import os
import sqlite3

from fastapi import FastAPI, HTTPException

import engine.api.main as _main
from engine.api import forex_readonly as _forex

_GETS_MAIN = (
    ("/status", _main.status),
    ("/live", _main.live),
    ("/scoreboard", _main.scoreboard),
    ("/curve", _main.curve),
    ("/api/shadow/structure", _main.shadow_structure),
    ("/api/shadow/confidence", _main.shadow_confidence),
    ("/api/shadow/validation", _main.shadow_validation),
)


def _conexao_ro(database_path: str) -> sqlite3.Connection:
    # Leitura real do DB do ensaio: mode=ro recusa qualquer escrita no
    # nivel do sqlite; busy_timeout absorve o runner escrevendo ao lado.
    conn = sqlite3.connect(
        "file:%s?mode=ro" % database_path, uri=True, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=3000")
    return conn


def _embrulhar(fn, db_path):
    def alvo(**kwargs):
        # registro: sem estado global - o override vale somente
        # neste contexto; chamadas intercaladas/paralelas usam cada
        # uma a propria conexao mode=ro (escrita impossivel).
        token = _main._db_override.set(lambda: _conexao_ro(db_path))
        try:
            return fn(**kwargs)
        except HTTPException:
            raise
        except (sqlite3.Error, OSError):
            raise HTTPException(503, "Dados do ensaio indisponiveis") from None
        finally:
            _main._db_override.reset(token)
    alvo.__signature__ = inspect.signature(fn)
    alvo.__name__ = fn.__name__
    return alvo


# Itens 1/21 (ordem registrada 03/12): bind validado publicado pelo
# entry (painel_readonly_main) ANTES do uvicorn subir a factory; o
# config_local RECUSA montar as rotas de escrita do Ajustes num host
# nao-loopback. Atributo de modulo, nao env (trava de estado global).
BIND_HOST = '127.0.0.1'


def create_app(*, database_path=None, host_root=None):
    db_path = database_path if database_path is not None else os.getenv("OMNIDAYT_DB")
    root = host_root if host_root is not None else os.getenv("OMNIDAYT_FOREX_ROOT")
    app = FastAPI(
        title="Omni Day Trade ENSAIO, painel somente leitura",
        docs_url=None, redoc_url=None, openapi_url=None)
    if db_path:
        for caminho, fn in _GETS_MAIN:
            app.add_api_route(caminho, _embrulhar(fn, db_path), methods=["GET"])

    @app.get("/preview-meta")
    def preview_meta() -> dict:
        return {"synthetic": False}

    @app.get("/saude")
    def saude() -> dict:
        # Painel de saude etapa 2: so leitura de JSON locais (work_root do
        # motor + network-watchdog.json do Driver, via ODT_NETWORK_WATCHDOG_JSON).
        from engine.data.saude_fontes import mercado_aberto_agora, painel_saude
        if not root:
            raise HTTPException(503, "Saude nao configurada")
        return painel_saude(root, os.getenv("ODT_NETWORK_WATCHDOG_JSON"),
                            mercado_aberto=mercado_aberto_agora(work_root=root))

    @app.get("/health")
    def health() -> dict:
        # decisão registrada: alvo do smoke do host (sobe via pythonw e
        # checa /health). Nao toca em DB: prova processo+rotas vivas.
        return {"ok": True, "readonly": True}

    if db_path or root:
        _fx = _forex.create_app(database_path=db_path, host_root=root)
        app.router.routes.extend(_fx.router.routes)
        # Driver 06:47 (opcao B): registros REAIS do runner continuo
        # (cycle-log + decisions), sem sintetizar voto; rotas
        # /continuo/* aditivas ao lado das do ensaio.
        from . import continuo_readonly as _cont
        _ct = _cont.create_app(database_path=db_path, host_root=root)
        app.router.routes.extend(_ct.router.routes)
    if os.getenv("OMNIDAYT_CONFIG_LOCAL") == "1":
        # v22x35.1 (decisão registrada): Configuracao Inicial do app
        # INSTALADO (token Deriv DEMO no Credential Manager). ADITIVO
        # e gated: as rotas de ESCRITA so existem com a env e bind
        # loopback (config_local recusa host fora de loopback).
        from . import config_local
        config_local.add_rotas(app, host=BIND_HOST)
    else:
        # Primeiro uso visivel: o GET de status (somente leitura, sem
        # segredo alem de presente/ausente) monta sempre, sem chave
        # escondida, para a tela principal mostrar a entrada do
        # assistente. Nenhuma rota de escrita entra neste ramo; o
        # ensaio readonly segue sem POST de configuracao.
        from . import atualizacao, primeiro_uso
        primeiro_uso.add_rota_status(app)
        atualizacao.add_rota_status(app)
    estatico_dir = os.getenv("OMNIDAYT_PAINEL_ESTATICO_DIR")
    if estatico_dir:
        # f9s (decisão registrada): painel estatico + rotas /api/* na
        # propria FastAPI; o processo Node deixa de existir neste modo.
        # Aditivo: sem a env, o app fica byte-identico ao modo Node.
        from . import painel_estatico
        painel_estatico.add_painel_estatico(
            app, static_dir=estatico_dir,
            api_base=os.getenv("OMNIDAYT_API_URL",
                               painel_estatico.BASE_PADRAO),
            # f9t: fail-closed - so NAO-readonly quando '0' explicito
            readonly=os.getenv("OMNIDAYT_PAINEL_READONLY") != "0",
            stop_bridge=os.getenv("OMNIDAYT_DEMO_STOP_BRIDGE") == "1",
            stop_url=os.getenv("OMNIDAYT_DEMO_STOP_URL",
                               "http://127.0.0.1:8100"),
            # f9w (decisão registrada): cache imutavel dos assets estaticos,
            # OFF por padrao.
            cache_estatico=os.getenv("OMNIDAYT_PAINEL_CACHE_ESTATICO")
            == "1",
            # v22x36b (Driver 15:35): work_root local do motor DEMO p/
            # as rotas relay/history/continuo lerem os arquivos do PC
            # (sem depender do engine em execucao). None = legado.
            forex_root=root)
    return app


app = create_app()
