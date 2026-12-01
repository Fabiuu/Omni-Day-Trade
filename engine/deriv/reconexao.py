"""Política de reconexão com backoff exponencial + jitter e estado persistido."""
from __future__ import annotations

import asyncio
import random
import time
from collections.abc import Awaitable, Callable
from typing import Any

import sqlite3
import sys

from engine.data.deriv_client import DerivError
from engine.storage import db


# Erros que NÃO devem ser retentados
FATAL_ERROR_CODES = {"RealAccountForbidden", "AuthorizationError"}


def _is_fatal_error(exc: Exception) -> bool:
    if isinstance(exc, DerivError):
        return exc.code in FATAL_ERROR_CODES
    if isinstance(exc, asyncio.CancelledError):
        return True
    return False



def _causa_eh_cancel(exc: BaseException) -> bool:
    """A excecao NASCEU de um cancel de parada? (ex.: CleanupErrorUnderCancel)

    Um cancel puro e BaseException e nunca cai no `except Exception` do loop
    (nao salva estado, nao retenta, nao faz backoff). Uma Exception cuja
    cadeia de causas tem CancelledError e esse MESMO evento de parada com
    outra roupagem: retenta-la consumiria o cancel e travaria o shutdown
    (run_once roda de novo para sempre). Regra: mesma simetria do cancel
    puro - propaga SEM salvar tentativa, SEM retry e SEM backoff.
    """
    visto: set[int] = set()
    atual: BaseException | None = exc
    while atual is not None and id(atual) not in visto:
        visto.add(id(atual))
        if isinstance(atual, asyncio.CancelledError):
            return True
        atual = atual.__cause__ or (
            None if atual.__suppress_context__ else atual.__context__)
    return False

class ReconnectPolicy:
    """Política stateless de backoff exponencial com jitter."""

    def __init__(
        self,
        base_delay: float = 1.0,
        max_delay: float = 60.0,
        max_attempts: int = 0,
        jitter: str = "full",
        max_total_s: float | None = None,
        rng=None,
    ) -> None:
        if base_delay <= 0:
            raise ValueError("base_delay deve ser > 0")
        if max_delay < base_delay:
            raise ValueError("max_delay deve ser >= base_delay")
        if jitter not in ("full", "decorrelated", "none"):
            raise ValueError("jitter deve ser 'full', 'decorrelated' ou 'none'")
        # v22m2f (decisão registrada): limite de TEMPO TOTAL
        # (max_total_s, None = legado por tentativas) e rng injetavel
        # (jitter com semente nos testes). ADITIVO: defaults mudam nada.
        if max_total_s is not None and max_total_s <= 0:
            raise ValueError("max_total_s deve ser > 0")

        self.base_delay = base_delay
        self.max_delay = max_delay
        self.max_attempts = max_attempts
        self.jitter = jitter
        self.max_total_s = max_total_s
        self._rng = rng if rng is not None else random
        self._prev_delay: float = 0.0  # para decorrelated jitter

    def next_delay(self, attempt: int) -> float:
        """Calcula o delay para a `attempt`-ésima tentativa (1-indexed)."""
        if attempt < 1:
            raise ValueError("attempt deve ser >= 1")

        # Backoff exponencial: base * 2^(attempt-1), limitado por max_delay
        delay = min(self.base_delay * (2 ** (attempt - 1)), self.max_delay)

        if self.jitter == "full":
            delay = self._rng.uniform(0, delay)
        elif self.jitter == "decorrelated":
            # Decorrelated jitter: random entre base_delay e 3 * prev_delay
            if self._prev_delay == 0:
                delay = self._rng.uniform(self.base_delay, delay * 3)
            else:
                delay = self._rng.uniform(self.base_delay, self._prev_delay * 3)
            delay = min(delay, self.max_delay)
        # jitter == "none": sem aleatoriedade

        self._prev_delay = delay
        return delay

    def should_retry(self, attempt: int, last_error: Exception | None) -> bool:
        """True se deve tentar de novo. False se atingiu max_attempts ou erro fatal."""
        if last_error is not None and _is_fatal_error(last_error):
            return False
        if self.max_attempts > 0 and attempt >= self.max_attempts:
            return False
        return True

    def tempo_esgotado(self, elapsed_s: float) -> bool:
        """v22m2f (decisão registrada): True se o tempo TOTAL desde a 1a
        falha passou do limite (exaustao por tempo -> exit 6 -> relaunch).
        Sem max_total_s configurado: nunca (contrato legado intacto)."""
        return self.max_total_s is not None and elapsed_s >= self.max_total_s


class ReconnectState:
    """Estado de reconexão persistido em engine_state."""

    def __init__(self, db_path: str, collector_name: str = "tick_recorder",
                 log=None) -> None:
        self.db_path = db_path
        self.collector_name = collector_name
        self._prefix = f"{collector_name}."
        self._log = log  # callable(causa, detalhe) ou None (sem log)

    def _folha(self, detalhe: str) -> None:
        if self._log is not None:
            self._log("coletor_runtime", detalhe)

    def _keys(self) -> tuple[str, str, str, str]:
        return (
            f"{self._prefix}attempts",
            f"{self._prefix}last_error",
            f"{self._prefix}last_success_ts",
            f"{self._prefix}healthy",
        )

    def load(self) -> dict:
        try:
            conn = db.connect(self.db_path)
        except sqlite3.Error:
            self._folha("sqlite_erro")
            raise
        except OSError:
            self._folha("disco_erro")
            raise
        try:
            attempts_key, error_key, success_key, healthy_key = self._keys()
            return {
                "attempts": int(db.get_engine_state(conn, attempts_key) or "0"),
                "last_error": db.get_engine_state(conn, error_key),
                "last_success_ts": db.get_engine_state(conn, success_key),
                "healthy": db.get_engine_state(conn, healthy_key) == "1",
            }
        except sqlite3.Error:
            self._folha("sqlite_erro")
            raise
        except OSError:
            self._folha("disco_erro")
            raise
        finally:
            # close sem mascarar (R22): falha do close loga folha propria e
            # so propaga quando NAO ha primaria em curso
            primaria = sys.exc_info()[0] is not None
            try:
                conn.close()
            except (sqlite3.Error, OSError) as exc:
                self._folha("sqlite_erro" if isinstance(exc, sqlite3.Error)
                            else "disco_erro")
                if not primaria:
                    raise

    def save(self, attempts: int, last_error: str | None, healthy: bool) -> None:
        try:
            conn = db.connect(self.db_path)
        except sqlite3.Error:
            self._folha("sqlite_erro")
            raise
        except OSError:
            self._folha("disco_erro")
            raise
        try:
            attempts_key, error_key, success_key, healthy_key = self._keys()
            db.set_engine_state(conn, attempts_key, str(attempts))
            if last_error is not None:
                db.set_engine_state(conn, error_key, last_error)
            db.set_engine_state(conn, healthy_key, "1" if healthy else "0")
        except sqlite3.Error:
            self._folha("sqlite_erro")
            raise
        except OSError:
            self._folha("disco_erro")
            raise
        finally:
            # close sem mascarar (R22): falha do close loga folha propria e
            # so propaga quando NAO ha primaria em curso
            primaria = sys.exc_info()[0] is not None
            try:
                conn.close()
            except (sqlite3.Error, OSError) as exc:
                self._folha("sqlite_erro" if isinstance(exc, sqlite3.Error)
                            else "disco_erro")
                if not primaria:
                    raise

    def reset_on_success(self) -> None:
        try:
            conn = db.connect(self.db_path)
        except sqlite3.Error:
            self._folha("sqlite_erro")
            raise
        except OSError:
            self._folha("disco_erro")
            raise
        try:
            attempts_key, error_key, success_key, healthy_key = self._keys()
            db.set_engine_state(conn, attempts_key, "0")
            db.set_engine_state(conn, error_key, "")
            db.set_engine_state(conn, success_key, str(int(time.time())))
            db.set_engine_state(conn, healthy_key, "1")
        except sqlite3.Error:
            self._folha("sqlite_erro")
            raise
        except OSError:
            self._folha("disco_erro")
            raise
        finally:
            # close sem mascarar (R22): falha do close loga folha propria e
            # so propaga quando NAO ha primaria em curso
            primaria = sys.exc_info()[0] is not None
            try:
                conn.close()
            except (sqlite3.Error, OSError) as exc:
                self._folha("sqlite_erro" if isinstance(exc, sqlite3.Error)
                            else "disco_erro")
                if not primaria:
                    raise


async def run_with_reconnect(
    db_path: str,
    collector_name: str,
    coro_factory: Callable[[], Awaitable[Any]],
    policy: ReconnectPolicy | None = None,
    on_attempt: Callable[[int, Exception | None], Awaitable[None]] | None = None,
    on_success: Callable[[], Awaitable[None]] | None = None,
    on_give_up: Callable[[Exception], Awaitable[None]] | None = None,
    log=None,
) -> Any:
    """
    Executa `coro_factory()` em loop com backoff exponencial + jitter.

    Args:
        db_path: caminho do SQLite para persistir estado.
        collector_name: nome do coletor (usado como prefixo nas chaves de engine_state).
        coro_factory: função que retorna a corrotina a ser executada (ex.: `recorder.run_once`).
        policy: política de backoff (usa defaults se None).
        on_attempt: callback async(attempt, last_error) antes de cada tentativa.
        on_success: callback async() após sucesso.
        on_give_up: callback async(error) ao desistir (max_attempts atingido).

    Returns:
        O resultado da primeira execução bem-sucedida de coro_factory().

    Raises:
        A última exceção se max_attempts for atingido ou erro fatal.
    """
    policy = policy or ReconnectPolicy()

    def _folha(detalhe: str) -> None:
        if log is not None:
            log("coletor_runtime", detalhe)

    state = ReconnectState(db_path, collector_name, log=log)

    # Carrega estado anterior
    saved = state.load()
    attempt = saved["attempts"] + 1
    last_error: Exception | None = None

    while True:
        if on_attempt:
            await on_attempt(attempt, last_error)

        try:
            result = await coro_factory()
            # Sucesso!
            state.reset_on_success()
            if on_success:
                await on_success()
            return result

        except Exception as exc:
            if _causa_eh_cancel(exc):
                raise  # parada pedida com cleanup falho: ver _causa_eh_cancel
            last_error = exc
            # Persiste estado de falha. Falha ao persistir PROPAGA e aborta
            # o loop (fail-closed, comportamento preexistente MANTIDO - a
            # folha interna do save ja logou sqlite/disco). Fail-open seria
            # mudanca funcional: proposta separada, pendente do Dev A.
            state.save(attempt, str(exc), healthy=False)

            # Verifica se deve tentar de novo
            if not policy.should_retry(attempt, exc):
                # terminal honesto (v6): recusa fatal de auth NAO e ws_queda;
                # esgotamento de retry NAO e backoff.
                if _is_fatal_error(exc):
                    _folha("autorizacao_recusada")
                else:
                    _folha("reconexao_esgotada")
                if on_give_up:
                    await on_give_up(exc)
                raise

            # Calcula delay e espera: loga SO depois da espera real
            # (cancel/erro no sleep nao vira linha de backoff)
            delay = policy.next_delay(attempt)
            await asyncio.sleep(delay)
            _folha("reconexao_backoff")
            attempt += 1
