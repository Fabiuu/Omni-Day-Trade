# coding: utf-8
"""Ponto de entrada da API readonly do painel sob pythonw (Driver 05:53,
smoke do host; regra decisão registrada: o launcher do teste e o MESMO
do app final - nada de contorno so no teste).

Por que existe: o uvicorn CLI configura StreamHandler(sys.stdout); sob
pythonw (sem console) sys.stdout/sys.stderr sao None e o processo CAI
ao configurar o log - a API readonly nem sobe. Aqui:
- log_config=None no uvicorn.run: NENHUM handler de console e criado;
- logging em ARQUIVO no diretorio do trial (OMNIDAYT_FOREX_ROOT, o
  work\ do ensaio): painel-api.log, utf-8, com os loggers do uvicorn;
- argv compativel com o que o launcher ja montava (--host/--port).

Uso (filho do launcher canonico ops/painel/iniciar-painel.ps1):
  pythonw -m engine.api.painel_readonly_main --host 127.0.0.1 --port <porta>
com OMNIDAYT_DB=<sqlite do ensaio> e OMNIDAYT_FOREX_ROOT=<work do ensaio>.
"""
from __future__ import annotations

import argparse
import logging
import logging.config
import os
import sys

import uvicorn

_REDIRECT = None  # mantem o handle vivo
_LEASE_VIVA = []  # posse exclusiva do painel (bug 12), fora do GC

APP_FACTORY = "engine.api.painel_readonly:create_app"
LOG_NOME = "painel-api.log"


def _log_dict(log_path: str) -> dict:
    # dictConfig SEM nenhum StreamHandler: seguro sob pythonw
    # (stdout/stderr None). Tudo vai para o arquivo do trial.
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "simples": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"},
        },
        "handlers": {
            "arquivo": {
                "class": "logging.FileHandler",
                "filename": log_path,
                "encoding": "utf-8",
                "formatter": "simples",
                "level": "INFO",
            },
        },
        "loggers": {
            "uvicorn": {"handlers": ["arquivo"], "level": "INFO",
                        "propagate": False},
            "uvicorn.error": {"handlers": ["arquivo"], "level": "INFO",
                              "propagate": False},
            "uvicorn.access": {"handlers": ["arquivo"], "level": "INFO",
                               "propagate": False},
        },
        "root": {"handlers": ["arquivo"], "level": "INFO"},
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8100)
    args = parser.parse_args(argv)
    # Itens 1/21 (ordem registrada 03/12): o painel (que com
    # OMNIDAYT_CONFIG_LOCAL=1 monta as rotas de escrita do Ajustes)
    # NUNCA escuta fora de loopback. Host nao-loopback = recusa
    # fail-closed, sem subir o servidor.
    if args.host not in ('127.0.0.1', 'localhost', '::1'):
        parser.error('host_fora_de_loopback_recusado:%s' % args.host)
    # Publica o bind validado no modulo do painel (atributo, NAO env:
    # a trava de estado global proibe os.environ fora dos entrypoints
    # permitidos): o config_local RECUSA montar as rotas de escrita do
    # Ajustes num host nao-loopback (defesa em profundidade, ordem
    # registrada 03/12).
    from engine.api import painel_readonly
    painel_readonly.BIND_HOST = args.host
    root = os.getenv("OMNIDAYT_FOREX_ROOT") or os.getcwd()
    os.makedirs(root, exist_ok=True)
    # Bug 12: instancia unica do painel por (work-root, porta). Painel
    # antigo orfao segurando a porta fazia o painel novo morrer no bind
    # enquanto o launcher aceitava o HTTP do antigo como "pronto" - duas
    # pilhas coexistindo. Sem posse: sai com rc 3 sem subir servidor.
    from pathlib import Path

    from engine.ops.durable_json import OwnerLease, StatusOwnerBusy
    try:
        lease = OwnerLease(
            Path(root) / ("painel-%d" % args.port)).acquire()
    except (StatusOwnerBusy, OSError):
        try:
            print("painel_duplicado_instancia_ja_ativa", file=sys.stderr)
        except Exception:
            pass  # pythonw sem stderr: o rc 3 e o sinal
        return 3
    _LEASE_VIVA.clear()
    _LEASE_VIVA.append(lease)
    log_path = os.path.join(root, LOG_NOME)
    logging.config.dictConfig(_log_dict(log_path))
    # decisão registrada: sob pythonw sys.stdout/sys.stderr sao
    # None - redireciona AMBOS para o arquivo do trial ANTES do uvicorn
    # (qualquer print/write fora do logging tambem cai no arquivo).
    global _REDIRECT
    _REDIRECT = open(log_path, 'a', encoding='utf-8')
    sys.stdout = _REDIRECT
    sys.stderr = _REDIRECT
    # log_config=None: uvicorn NAO instala seus handlers de console
    # (que quebram sob pythonw); o logging ja esta no arquivo acima.
    uvicorn.run(APP_FACTORY, factory=True, host=args.host, port=args.port,
                log_config=None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
