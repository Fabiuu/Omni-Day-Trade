"""conftest raiz: hardening de timeout (decisão registrada).

Aditivo: nao toca tests/conftest.py (servidor falso Deriv) nem testes legados.

1) Metodo do pytest-timeout por plataforma:
   - Linux: signal (main thread; interrompe so o teste, sem matar a sessao).
   - Windows: thread (SIGALRM nao existe; unico metodo disponivel).
   Respeita override por CLI (--timeout-method) e por pytest.ini.

2) Testes feed_smoke: marcador timeout(180). Sozinhos levam ~30s (esperas
   reais de feed), mas sob contencao da suite completa cruzam o teto de 60s
   e abortavam a sessao inteira. 180s cobre a variancia sem mascara infinita.

3) Testes marcados slow (ensaio completo): marcador timeout(600). O ensaio
   aguarda safety timeout de ~370s (ver pytest.ini), acima do default 60s;
   600s cobre o caso legitimo e ainda mata travamento real.

4) test_no_signal_documented_with_unavailable_feeds: timeout(300). Roda o
   runner em TEMPO REAL com --max-minutes 1 (~60,5s solo, mais sob
   contencao): o default de 60s morde no meio da passada legitima e, com o
   metodo signal, o Timeout pode ser engolido por except amplo do runner,
   deixando o teste girar sem teto (observado na suite de 21/11: 18 min
   parado). 300s nunca dispara no caso legitimo e ainda limita hang real.
"""

import sys

import pytest

_FEED_SMOKE_TIMEOUT_S = 180
_SLOW_TIMEOUT_S = 600
_LIVE_RUNNER_1MIN_TIMEOUT_S = 300

# Guarda de vazamento de clock (decisão registrada): fixture autouse
# confere, no teardown de CADA teste, se as funcoes de relogio continuam
# sendo as originais. Um teste que patcha time.time/monotonic/perf_counter
# ou asyncio.sleep sem restaurar congela o relogio global da suite (o
# deadline do runner nunca chega e ate o duration do pytest congela).
# Autouse sobe antes das fixtures do teste, entao o teardown dela roda
# DEPOIS do monkeypatch restaurar: sem falso positivo.
_CLOCK_FUNCS = ("time", "monotonic", "perf_counter", "sleep")


@pytest.fixture(autouse=True)
def _clock_leak_guard():
    import asyncio as _asyncio
    import time as _time

    originais = {nome: getattr(_time, nome) for nome in _CLOCK_FUNCS}
    asyncio_sleep = _asyncio.sleep
    yield
    vazou = [
        nome
        for nome, func in originais.items()
        if getattr(_time, nome) is not func
    ]
    if _asyncio.sleep is not asyncio_sleep:
        vazou.append("asyncio.sleep")
    if vazou:
        raise AssertionError(
            "clock vazou neste teste (nao restaurou): " + ", ".join(vazou)
        )


@pytest.fixture(autouse=True)
async def _asyncio_task_leak_guard(request):
    """decisão registrada (pre-autorizado): reset de estado entre testes.

    Task asyncio pendente deixada por um teste continua girando no
    epoll do loop e pode travar o teste seguinte (livelock observado
    na suite r2/r5 de 21/11, ~38% CPU em epoll; e o timeout signal e
    engolido por except amplo, ver nota 4 acima). No teardown de cada
    teste async (asyncio_mode=auto: detectado por coroutine, nao por
    marker), cancela as tasks pendentes do loop do teste ANTES de o
    plugin fechar o loop. Aditivo: nao toca em teste nenhum; para
    teste sincrono e no-op imediato.
    """
    import asyncio as _asyncio

    yield
    if not _asyncio.iscoroutinefunction(
        getattr(request.node, "function", None)
    ):
        return
    try:
        loop = _asyncio.get_running_loop()
    except RuntimeError:
        return
    pendentes = [
        t
        for t in _asyncio.all_tasks(loop)
        if t is not _asyncio.current_task(loop) and not t.done()
    ]
    for t in pendentes:
        t.cancel()
    if pendentes:
        await _asyncio.gather(*pendentes, return_exceptions=True)


def pytest_configure(config):
    if config.getvalue("timeout_method") is None and not config.getini(
        "timeout_method"
    ):
        config.option.timeout_method = (
            "signal" if sys.platform.startswith("linux") else "thread"
        )


def pytest_report_header(config):
    """Seed do pytest-randomly no header (so quando o plugin esta ativo)."""
    seed = getattr(config.option, "randomly_seed", None)
    if seed is None or not config.pluginmanager.hasplugin("randomly"):
        return None
    return f"randomly seed: {seed}"


def pytest_collection_modifyitems(config, items):
    for item in items:
        if "feed_smoke" in item.nodeid:
            item.add_marker(pytest.mark.timeout(_FEED_SMOKE_TIMEOUT_S))
        elif "test_no_signal_documented_with_unavailable_feeds" in item.nodeid:
            item.add_marker(
                pytest.mark.timeout(_LIVE_RUNNER_1MIN_TIMEOUT_S)
            )
        elif item.get_closest_marker("slow") is not None:
            item.add_marker(pytest.mark.timeout(_SLOW_TIMEOUT_S))


# --- Higiene de arvore (dono, pacote 4) -----------------------------
# 1) Todo teste roda com OMNI_REAL_CONFIG_ROOT e ODT_WORK_ROOT apontando para
#    tmp: nenhum teste escreve config/real.json (nem outro estado) na arvore.
#    Teste que define a env por conta propria (monkeypatch) segue valendo.
# 2) Guarda: lista de arquivos da arvore antes/depois da sessao; arquivo NOVO
#    dentro do repo (fora de caches/venv/node_modules) faz a sessao falhar.
import os as _os_h

_HIGIENE_SKIP = {'.git', 'node_modules', '__pycache__', '.pytest_cache',
                 '.venv', 'venv', '.mypy_cache', '.ruff_cache', 'dist'}
_HIGIENE_ANTES = {}


def _lista_arvore(raiz):
    out = set()
    for d, dirs, files in _os_h.walk(raiz):
        dirs[:] = [x for x in dirs if x not in _HIGIENE_SKIP
                   and not x.startswith('venv')]
        for f in files:
            if not f.endswith(('.pyc', '.pyo')):
                out.add(_os_h.path.relpath(_os_h.path.join(d, f), raiz))
    return out


@pytest.fixture(autouse=True)
def _higiene_real_config_e_work_root(tmp_path_factory, monkeypatch):
    base = tmp_path_factory.mktemp('higiene')
    (base / 'config').mkdir()
    monkeypatch.setenv('OMNI_REAL_CONFIG_ROOT', str(base / 'config'))
    monkeypatch.setenv('ODT_WORK_ROOT', str(base))
    # Keep relative fallback logs out of the checkout; explicit test overrides still win.
    monkeypatch.setenv('ODT_HOME', str(base))
    yield


def pytest_sessionstart(session):
    _HIGIENE_ANTES['raiz'] = str(session.config.rootpath)
    _HIGIENE_ANTES['lista'] = _lista_arvore(_HIGIENE_ANTES['raiz'])


def pytest_sessionfinish(session, exitstatus):
    if 'lista' not in _HIGIENE_ANTES:
        return
    novos = sorted(_lista_arvore(_HIGIENE_ANTES['raiz']) - _HIGIENE_ANTES['lista'])
    if novos:
        import sys
        print('\nHIGIENE: regra=arquivo_novo_no_checkout '
              f'total={len(novos)} exit_antes={session.exitstatus}', file=sys.stderr)
        for caminho in novos:
            print(f'HIGIENE: arquivo={caminho!r}', file=sys.stderr)
        if session.exitstatus == 0:
            session.exitstatus = 1


# 3) Guarda de keyring (achado do gate Windows 28/11): nenhum teste le o
#    Credential Manager REAL. O backend WinVaultKeyring vira falso que
#    devolve None (falha fechada); testes que querem simular segredos
#    seguem usando monkeypatch.setitem(sys.modules, ...) por cima.
import types as _types_h


class _KeyringFalsoFechado:
    def get_password(self, servico, usuario):
        return None

    def set_password(self, *a, **k):
        raise RuntimeError('keyring real bloqueado em teste')

    def delete_password(self, *a, **k):
        raise RuntimeError('keyring real bloqueado em teste')


@pytest.fixture(autouse=True)
def _higiene_keyring_falso(monkeypatch):
    win = _types_h.ModuleType('keyring.backends.Windows')
    win.WinVaultKeyring = _KeyringFalsoFechado
    win._KEYRING_FALSO_DE_TESTE = True
    monkeypatch.setitem(sys.modules, 'keyring', _types_h.ModuleType('keyring'))
    monkeypatch.setitem(sys.modules, 'keyring.backends',
                        _types_h.ModuleType('keyring.backends'))
    monkeypatch.setitem(sys.modules, 'keyring.backends.Windows', win)
    yield


@pytest.fixture(autouse=True)
def _omni_env_leak_guard():
    """Restaura variaveis OMNI_* e ODT_* apos cada teste.

    Estado compartilhado entre workers fazia teste flaky em paralelo
    (regressoes de nodeid): harness gravava os.environ direto sem
    restaurar e o valor vazava para o proximo teste do mesmo worker.
    """
    import os as _os

    antes = {k: v for k, v in _os.environ.items()
             if k.startswith(('OMNI_', 'ODT_'))}
    yield
    for chave in [k for k in _os.environ
                  if k.startswith(('OMNI_', 'ODT_')) and k not in antes]:
        del _os.environ[chave]
    for chave, valor in antes.items():
        if _os.environ.get(chave) != valor:
            _os.environ[chave] = valor


@pytest.fixture(autouse=True)
def _cwd_leak_guard():
    """Restaura o diretorio de trabalho apos cada teste.

    Harness que faz chdir sem restaurar vaza estado para o proximo
    teste do mesmo worker e gera flaky em paralelo.
    """
    import os as _os

    antes = _os.getcwd()
    yield
    if _os.getcwd() != antes:
        _os.chdir(antes)


@pytest.fixture(autouse=True)
def _syspath_leak_guard():
    """Restaura sys.path apos cada teste.

    Harness que insere caminho sem remover vaza estado para o
    proximo teste do mesmo worker e gera flaky em paralelo.
    """
    antes = list(sys.path)
    yield
    if sys.path != antes:
        sys.path[:] = antes
