"""Sentinela "sem caminho de compra" do ensaio caçador (fase 0).

NÃO é garantia universal: o relatório registra "nenhum caminho de compra
observado no ensaio fechado". Checagens, todas ANTES dos imports do caçador:
1. rede bloqueada: socket.socket/create_connection/getaddrinfo/gethostbyname*
   trocados por stub que levanta; canário confirma que levantam;
2. sys.modules sem módulos proibidos (antes e depois dos imports);
3. superfície de imports estática (AST) dos módulos do ensaio sem proibidos;
4. ambiente do filho montado SÓ por allowlist de nomes; denylist de nomes
   sensíveis verificada por PRESENÇA — valores nunca lidos nem impressos.
Sem credentials/vault/config/DB real: o ensaio usa só root novo privado.
"""
from __future__ import annotations

import ast
import os
import sys

FORBIDDEN_MODULE_PREFIXES = (
    "engine.execution", "engine.deriv", "engine.data.deriv_client",
    "engine.api", "engine.bridge", "engine.relay", "engine.launcher",
    "engine.application", "websockets", "websocket", "requests", "httpx",
    "aiohttp", "urllib3",
)
ENSAYO_MODULES = (
    "engine.signals.hunter",
    "engine.signals.sweep_retest",
    "engine.data.history_repository",
    "engine.data.forex_universe_20261112",
    "engine.models",
    "engine.jobs.hunter_shadow_rehearsal",
    "engine.ops.sql_allowlist",
    "engine.ops.buy_sentinel",
    "engine.ops.durable_json",
    "engine.ops.filelock",
)
ENV_DENY_SUBSTRINGS = ("TOKEN", "SECRET", "PASSWORD", "CREDENTIAL", "APIKEY", "API_KEY", "PRIVATE")
ENV_DENY_PREFIXES = ("DERIV_", "AWS_")
CHILD_ENV_ALLOWLIST = ("PATH", "HOME", "LANG", "LC_ALL", "TZ", "PYTHONPATH", "TMPDIR",
                       "WEBSOCKETS_MAX_FRAGMENTS")
SENTINEL_PHRASE = "nenhum caminho de compra observado no ensaio fechado"


def build_child_env(parent_env) -> dict:
    """Ambiente do filho SÓ com nomes da allowlist presentes no pai."""
    return {k: parent_env[k] for k in CHILD_ENV_ALLOWLIST if k in parent_env}


def check_env(env) -> list:
    """Nomes proibidos PRESENTES (só nomes; valores nunca lidos/impressos)."""
    bad = []
    for name in env:
        upper = name.upper()
        if upper.startswith(ENV_DENY_PREFIXES) or any(s in upper for s in ENV_DENY_SUBSTRINGS):
            bad.append(name)
    return sorted(bad)


def check_modules_loaded() -> list:
    """Módulos proibidos já carregados em sys.modules."""
    return sorted(m for m in sys.modules
                  if any(m == p or m.startswith(p + ".") for p in FORBIDDEN_MODULE_PREFIXES))


def check_import_surface(repo_root) -> list:
    """Imports estáticos proibidos nos módulos do ensaio. Retorna ['mod: imp']."""
    violations = []
    for mod in ENSAYO_MODULES:
        path = os.path.join(repo_root, *mod.split(".")) + ".py"
        if not os.path.exists(path):
            violations.append("%s: arquivo ausente" % mod)
            continue
        with open(path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for n in names:
                if any(n == p or n.startswith(p + ".") for p in FORBIDDEN_MODULE_PREFIXES):
                    violations.append("%s: %s" % (mod, n))
    return sorted(violations)


_ORIGINAL_SOCKETS = {}


def block_network():
    """Troca primitivas de rede por stub que levanta. Idempotente."""
    import socket

    def _blocked(*_a, **_k):
        raise RuntimeError("rede bloqueada no ensaio fechado (sentinela)")

    for name in ("socket", "create_connection", "getaddrinfo",
                 "gethostbyname", "gethostbyname_ex"):
        if name not in _ORIGINAL_SOCKETS:
            _ORIGINAL_SOCKETS[name] = getattr(socket, name)
        setattr(socket, name, _blocked)


def unblock_network():
    """Restaura as primitivas originais (testes no mesmo processo)."""
    import socket
    for name, orig in _ORIGINAL_SOCKETS.items():
        setattr(socket, name, orig)
    _ORIGINAL_SOCKETS.clear()


def network_canary() -> bool:
    """True sse as primitivas bloqueadas levantam RuntimeError do stub."""
    import socket
    for call in (lambda: socket.getaddrinfo("example.invalid", 80),
                 lambda: socket.socket(),
                 lambda: socket.create_connection(("127.0.0.1", 9), timeout=1)):
        try:
            call()
        except RuntimeError:
            continue
        except Exception:
            return False  # levantou, mas não o nosso stub
        return False  # NÃO levantou: rede não bloqueada
    return True
