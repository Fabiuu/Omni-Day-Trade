"""Ponte stop(threading.Event) -> asyncio para o coletor contínuo (fiação (a)).

O bridge é stdlib puro e NÃO importa nada do engine no nível de módulo:
a fábrica padrão (_build_recorder) só importa engine quando chamada. Isso
deixa o bridge testável offline com fakes injetados, sem stubs de módulo
do engine (stubs de TERCEIROS - websockets/pydantic-settings - são dos
probes, declarados lá).

Contrato com o Launcher (launcher/controller.py): work(stop) roda numa
thread daemon do Launcher e DEVE retornar antes do STOP_TIMEOUT_S (10s).

ARQUITETURA (v4, negativos do Dev A): o deadline NÃO pode morar dentro
do asyncio.run (um coletor que suprima também o cancel do shutdown trava
o _cancel_all_tasks e nada lá dentro chega ao caller - reproduzido), e um
supervisor que RETORNA com a thread interna viva MOVE o vazamento: o
Launcher veria o worker morto, liberaria a trava e uma 2ª instância
iniciaria (dupla coleta/escrita - reproduzido). Por isso:

- o asyncio.run roda numa thread interna (daemon, "coletor-asyncio") e o
  SUPERVISOR (a thread do caller) observa com teto CANCEL_TIMEOUT_S = 5s
  (metade do STOP_TIMEOUT_S do Launcher, margem declarada);
- REGRA DE OURO: work() NUNCA retorna enquanto a thread interna viver.
  Estourado o teto com ela viva, o estouro fica REGISTRADO e o work()
  segue bloqueado: o Launcher vê o worker VIVO, mantém estado 'stopping'
  e a TRAVA RETIDA (fail-closed: nenhuma 2ª instância abre) até o TÉRMINO
  REAL da thread interna;
- StopTimeoutError é só STATUS de falha, levantado DEPOIS do término real
  confirmado (nunca confirmação de encerramento, nunca rc0 tardio).

Classificação de saída (toda saída é explícita, sempre pós-morte real):
  rc 0                      parada pedida E cleanup ok (CancelledError puro)
  CleanupErrorUnderCancel   parada pedida MAS cleanup falhou (nunca rc0)
  StopTimeoutError          a parada passou do teto (status; identidade da
                            exceção interna tem precedência se houver)
  RuntimeError              coletor retornou/cancelou fora de um stop nosso
  <exceção do coletor>      coletor morreu sozinho: identidade propagada

LACUNA declarada: um coletor que suprima o cancel PARA SEMPRE deixa o
work() bloqueado para sempre (thread daemon interna viva; o Launcher
segura a trava em 'stopping' - fail-closed, sem 2ª instância, sem
mentira). Thread não se mata in-process; isolamento em processo (kill
real e pontual) fica como proposta separada - ele troca a identidade de
exceções por valor de objeto (pickle), o que o contrato atual veda.
"""
from __future__ import annotations

import asyncio
import threading
import time
from typing import Awaitable, Callable, Protocol


class _Recorder(Protocol):
    def run_forever(self) -> Awaitable: ...


class StopTimeoutError(RuntimeError):
    """Coletor suprimiu o cancel de parada além de CANCEL_TIMEOUT_S."""


def _build_recorder() -> _Recorder:
    """Fábrica real: imports do engine AQUI (nunca no import deste módulo)."""
    from engine.bridge import odt_logger
    from engine.config import get_settings
    from engine.data.deriv_client import DerivClient, PublicDerivClient, PUBLIC_OPTIONS_WS
    from engine.data.tick_recorder import TickRecorder

    log = odt_logger.log_erro
    try:
        settings = get_settings()
    except Exception:
        log("coletor_runtime", "config_invalida")
        raise
    if settings.deriv_ws_url == PUBLIC_OPTIONS_WS:
        client = PublicDerivClient(log=log)
        symbols = ["R_100"]
    else:
        client = DerivClient(settings.deriv_ws_url, settings.deriv_app_id,
                             settings.deriv_api_token, log=log)
        symbols = settings.symbols
    return TickRecorder(client, settings.database_path, symbols, log=log)


_POLL_S = 0.2          # latência máxima adicionada à percepção do stop
CANCEL_TIMEOUT_S = 5.0  # < STOP_TIMEOUT_S do Launcher (10s): a ponte resolve ANTES


async def _run(stop: threading.Event, recorder: _Recorder) -> int:
    task = asyncio.ensure_future(recorder.run_forever())
    requested = False
    while not task.done():
        if stop.is_set() and not requested:
            task.cancel("parada solicitada pelo launcher")
            requested = True
        # O teto NÃO mora aqui (ver docstring): quem o impõe é o supervisor
        # fora do asyncio.run. Aqui dentro um coletor supressor congela o
        # shutdown e qualquer raise seria invisível ao caller.
        # asyncio.wait NÃO cancela a tarefa ao vencer o timeout
        # (wait_for cancelaria - mesmo erro já corrigido no consume())
        await asyncio.wait({task}, timeout=_POLL_S)
    # Órfãos: checados no MESMO loop, ANTES do asyncio.run encerrar
    # (testar órfão em loop novo mascararia: o shutdown cancela tudo).
    others = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
    if others:
        raise RuntimeError(f"tarefas órfãs ao parar: {len(others)}")
    if requested:
        try:
            task.result()
        except asyncio.CancelledError:
            return 0  # parada limpa: cancel puro, cleanup ok
        # CleanupErrorUnderCancel (do run_once) ou outra falha real durante a
        # parada: sobe com identidade. NUNCA vira rc0 com cleanup pendente.
        exc = task.exception()
        if exc is not None:
            raise exc
        # Suprimiu o nosso cancel mas terminou normal: sem falha interna a
        # propagar; quem classifica o ATRASO (StopTimeoutError) é o supervisor.
        return 0
    if task.cancelled():
        raise RuntimeError("coletor cancelado por origem desconhecida "
                           "(stop não foi desta ponte)")
    exc = task.exception()
    if exc is not None:
        raise exc  # coletor morreu sozinho: identidade preservada
    raise RuntimeError("coletor retornou normalmente sem stop: "
                       "encerramento não classificado")


def collector_work(stop: threading.Event, *,
                   factory: Callable[[], _Recorder] = _build_recorder) -> int:
    """work(stop) injetável no Launcher.main(work=...).

    Stop já setado na entrada: retorna 0 SEM chamar a factory (nada é
    construído, nenhum efeito de config/cliente acontece).
    """
    if stop.is_set():
        return 0
    return _supervisar(stop, factory)


def _supervisar(stop: threading.Event, factory: Callable[[], _Recorder]) -> int:
    """Supervisor FORA do asyncio.run, dono do teto CANCEL_TIMEOUT_S.

    REGRA DE OURO (v4): esta função NUNCA retorna enquanto a thread
    interna viver - retornar com ela viva liberaria a trava do Launcher
    com coletor ativo (dupla instância). Estourado o teto, o estouro é
    registrado e a espera CONTINUA até o término real; o StopTimeoutError
    (só STATUS) sobe depois da morte confirmada. Falha visível no Launcher
    enquanto isso: quit() devolve False, estado 'stopping', trava retida.
    """
    caixa: dict = {}

    def alvo() -> None:
        try:
            caixa["rc"] = asyncio.run(_run(stop, factory()))
        except BaseException as exc:  # identidade preservada, sem log aqui
            caixa["exc"] = exc

    th = threading.Thread(target=alvo, name="coletor-asyncio", daemon=True)
    th.start()
    t_stop = None
    # Poll fino o bastante para OBSERVAR o stop antes da morte: com poll
    # mais grosso que o teto, a primeira observação cai no instante da
    # morte e o atraso mediria zero (falso rc0).
    poll = min(_POLL_S, CANCEL_TIMEOUT_S / 10)
    while True:
        # Checar o stop ANTES de esperar: join() retorna no instante da
        # morte, e marcar t_stop ali zeraria a medida do atraso.
        if stop.is_set() and t_stop is None:
            t_stop = time.monotonic()
        if not th.is_alive():
            break
        # NUNCA raise com a thread viva: retornar liberaria a trava do
        # Launcher com coletor ativo (dupla instância - negativo do Dev A).
        th.join(poll)
    t_morte = time.monotonic()
    # Thread interna confirmada morta: agora classifica.
    if "exc" in caixa:
        raise caixa["exc"]  # identidade da falha real tem precedência
    if t_stop is not None and t_morte - t_stop > CANCEL_TIMEOUT_S:
        raise StopTimeoutError(
            f"coletor suprimiu o cancel por mais de {CANCEL_TIMEOUT_S}s "
            "(término real confirmado depois do teto)")
    return caixa["rc"]
