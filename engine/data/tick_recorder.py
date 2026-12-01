"""Coleta contínua de ticks e persistência no SQLite."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import sqlite3
import sys
import time

from engine.config import get_settings
from engine.data.deriv_client import DerivClient, PublicDerivClient, PublicEndpointBlocked, DerivError
from engine.storage import db


class CleanupErrorUnderCancel(Exception):
    """Cancel de parada + falha de cleanup: nem 'limpo' nem 'so cancel'.

    .falha = a excecao real do cleanup (identidade preservada); a causa
    explicita (__cause__) e o CancelledError da parada (proveniencia).
    So e levantada nesse par exato; mensagem carrega SO o tipo da falha.
    """

    def __init__(self, falha: BaseException):
        self.falha = falha
        super().__init__(f"cancel com cleanup falho: {type(falha).__name__}")


PUBLIC_COLLECTOR_KEY = "public_options_R_100_v1"
PUBLIC_MAX_ATTEMPTS = 3


class PublicRetryBudgetError(DerivError):
    def __init__(self, reason):
        super().__init__("PublicRetryBudget", reason)


class TickRecorder:
    def __init__(self, client: DerivClient | PublicDerivClient, db_path: str, symbols: list[str],
                 log=None):
        self.client = client
        self.db_path = db_path
        self.symbols = symbols
        self._log = log  # callable(causa, detalhe) ou None (sem log)
        # Detecta modo público (cliente sem token, sem app_id, endpoint público)
        self._is_public = isinstance(client, PublicDerivClient)
        self._public_running = False

    def _folha(self, detalhe: str) -> None:
        if self._log is not None:
            self._log("coletor_runtime", detalhe)

    async def run_once(self, max_ticks: int | None = None) -> int:
        db_executor = ThreadPoolExecutor(max_workers=1)
        loop = asyncio.get_running_loop()
        try:
            conn = await loop.run_in_executor(db_executor, db.connect, self.db_path)
        except sqlite3.Error:
            db_executor.shutdown(wait=False)  # conexao falhou: nao vaza pool
            self._folha("sqlite_erro")
            raise
        except OSError:
            db_executor.shutdown(wait=False)
            self._folha("disco_erro")
            raise
        total = 0
        tasks: list[asyncio.Task] = []
        try:
            await self.client.connect()
            # Modo público: NUNCA chama authorize (token forçado vazio)
            # Modo legado: chama authorize se houver token
            if not self._is_public and getattr(self.client, 'token', None):
                await self.client.authorize()

            async def consume(symbol: str) -> None:
                nonlocal total
                iterator = self.client.subscribe_ticks(symbol).__aiter__()
                batch = []
                eof = False  # fix funcional R23: EOF do WS NAO e sucesso
                pendente = None  # Task do __anext__ em curso (canario timeout)
                try:
                    while max_ticks is None or total < max_ticks:
                        if pendente is None:
                            pendente = asyncio.ensure_future(iterator.__anext__())
                        # asyncio.wait NAO cancela o __anext__ ao vencer o
                        # timeout (wait_for cancelava: o generator fechava e
                        # o StopAsyncIteration seguinte era ESPIRIO - silencio
                        # de mercado virava EOF/Disconnect falso).
                        done, _p = await asyncio.wait({pendente}, timeout=1)
                        if not done:
                            continue  # silencio: __anext__ SEGUE pendente
                        try:
                            tick = pendente.result()
                        except StopAsyncIteration:
                            eof = True  # gerador TERMINOU (StopAsyncIteration real do iterador; a origem remota depende de subscribe_ticks)
                            pendente = None
                            break
                        pendente = None
                        batch.append(tick)
                        if batch and (len(batch) >= 20 or max_ticks is not None and total + len(batch) >= max_ticks):
                            if max_ticks is not None:
                                batch = batch[:max_ticks - total]
                            try:
                                await asyncio.get_running_loop().run_in_executor(
                                    db_executor, db.insert_ticks, conn, batch
                                )
                            except sqlite3.Error:
                                self._folha("sqlite_erro")
                                raise
                            except OSError:
                                self._folha("disco_erro")
                                raise
                            total += len(batch)
                            batch = []
                    if batch:
                        # flush do lote restante DESTE consumidor. LACUNA
                        # EXPRESSA (preexistente, NAO coberta neste patch):
                        # multi-simbolo - o raise do EOF em um simbolo cancela os
                        # demais consumidores via gather e os lotes parciais deles
                        # em memoria se perdem. NAO declarar "EOF nao perde ticks".
                        if max_ticks is not None:
                            batch = batch[:max_ticks - total]
                        try:
                            await asyncio.get_running_loop().run_in_executor(
                                db_executor, db.insert_ticks, conn, batch
                            )
                        except sqlite3.Error:
                            self._folha("sqlite_erro")
                            raise
                        except OSError:
                            self._folha("disco_erro")
                            raise
                        total += len(batch)
                        batch = []
                    if eof:
                        # EOF limpo NAO zera o backoff: sinaliza falha p/ o
                        # run_with_reconnect reconectar (antes retornava "sucesso")
                        raise DerivError("Disconnect", "EOF do WS")
                finally:
                    # sem task/gerador orfao: cancela o __anext__ pendente (se
                    # houver), aguarda, e fecha o gerador desta assinatura
                    if pendente is not None:
                        if not pendente.done():
                            pendente.cancel()
                        await asyncio.gather(pendente, return_exceptions=True)
                    await iterator.aclose()

            tasks = [asyncio.create_task(consume(symbol)) for symbol in self.symbols]
            await asyncio.gather(*tasks)
            return total
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            # Cleanup estilo R22: TODOS os passos rodam para falhas
            # Exception TESTADAS; a 1a excecao de cleanup so propaga se NAO
            # houver primaria em curso (identidade preservada). NAO COBERTO
            # (declarado): cancelamento externo DURANTE um close (BaseException
            # propaga e pula os passos restantes) e cancelamento na criacao
            # da conexao. client.close() falho NAO gera linha: cleanup falho
            # nao prova queda remota (Dev A, 1a leitura R23). LACUNA
            # EXPRESSA: codigo proprio de fechamento/cleanup pendente de
            # aprovacao do Dev A p/ entrar na tabela _CAUSAS.
            primaria = sys.exc_info()[0] is not None
            falha_cleanup = None
            try:
                await self.client.close()
            except Exception as exc:
                falha_cleanup = exc  # sem linha de log (lacuna declarada)
            try:
                await loop.run_in_executor(db_executor, conn.close)
            except sqlite3.Error as exc:
                self._folha("sqlite_erro")
                falha_cleanup = falha_cleanup or exc
            except OSError as exc:
                self._folha("disco_erro")
                falha_cleanup = falha_cleanup or exc
            db_executor.shutdown(wait=True)
            primaria_exc = sys.exc_info()[1]
            if falha_cleanup is not None and isinstance(primaria_exc,
                                                         asyncio.CancelledError):
                # Parada pedida (cancel) + cleanup FALHO: NUNCA reportar como
                # desligamento limpo (a ponte devolveria rc0 com socket
                # pendente). O cancel segue como causa explicita.
                # Regra R22 mantida nos demais casos: primaria NAO-cancel
                # tem prioridade e a falha de cleanup nao a mascara.
                raise CleanupErrorUnderCancel(falha_cleanup) from primaria_exc
            if not primaria and falha_cleanup is not None:
                raise falha_cleanup

    def _public_budget_preflight(self):
        """Public-only persisted scope. No migration/reset from legacy keys.

        Missing attempts = fresh scope (0). A canonical nonnegative decimal
        string is required otherwise. Exhausted/invalid state never connects.
        A persisted HTTP block is sticky across new recorder/process instances.
        """
        conn = db.connect(self.db_path)
        try:
            raw = db.get_engine_state(conn, PUBLIC_COLLECTOR_KEY + ".attempts")
            last_error = db.get_engine_state(conn, PUBLIC_COLLECTOR_KEY + ".last_error")
            if raw is None:
                attempts = 0
            elif (type(raw) is str and raw.isascii() and raw.isdecimal()
                  and str(int(raw)) == raw):
                attempts = int(raw)
            else:
                raise PublicRetryBudgetError("invalid_state")
            if attempts >= PUBLIC_MAX_ATTEMPTS:
                raise PublicRetryBudgetError("exhausted")
            if last_error is not None and str(last_error).startswith("PublicEndpointBlocked:"):
                raise PublicRetryBudgetError("blocked_state")
            return attempts
        finally:
            primary = sys.exc_info()[0] is not None
            try:
                conn.close()
            except Exception:
                if not primary:
                    raise

    async def run_forever(self) -> None:
        if not self._is_public:
            return await self._run_forever_impl()
        if self._public_running:
            raise PublicRetryBudgetError("already_running")
        self._public_running = True
        try:
            self._public_budget_preflight()
            return await self._run_forever_impl()
        finally:
            self._public_running = False

    async def _run_forever_impl(self) -> None:
        from engine.deriv.reconexao import ReconnectPolicy, run_with_reconnect

        async def on_attempt(attempt: int, last_error: Exception | None) -> None:
            conn = None
            try:
                conn = db.connect(self.db_path)
                if self._is_public:
                    if type(attempt) is not int or not 1 <= attempt <= PUBLIC_MAX_ATTEMPTS:
                        raise PublicRetryBudgetError("exhausted")
                    # Reserve durably BEFORE coro_factory can open a socket.
                    # Crash/cancel does not restore a consumed attempt.
                    db.set_engine_state(conn, PUBLIC_COLLECTOR_KEY + ".attempts", str(attempt))
                err_msg = str(last_error) if last_error else ""
                db.log_journal(conn, "reconnect_attempt", {"attempt": attempt, "error": err_msg})
            except sqlite3.Error:
                self._folha("sqlite_erro")
                raise
            except OSError:
                self._folha("disco_erro")
                raise
            finally:
                if conn is not None:
                    # close sem mascarar (R22): folha propria; so propaga
                    # sem primaria em curso
                    primaria = sys.exc_info()[0] is not None
                    try:
                        conn.close()
                    except (sqlite3.Error, OSError) as exc:
                        self._folha("sqlite_erro" if isinstance(exc, sqlite3.Error)
                                    else "disco_erro")
                        if not primaria:
                            raise

        async def on_success() -> None:
            conn = None
            try:
                conn = db.connect(self.db_path)
                db.log_journal(conn, "reconnect_success", {})
            except sqlite3.Error:
                self._folha("sqlite_erro")
                raise
            except OSError:
                self._folha("disco_erro")
                raise
            finally:
                if conn is not None:
                    # close sem mascarar (R22): folha propria; so propaga
                    # sem primaria em curso
                    primaria = sys.exc_info()[0] is not None
                    try:
                        conn.close()
                    except (sqlite3.Error, OSError) as exc:
                        self._folha("sqlite_erro" if isinstance(exc, sqlite3.Error)
                                    else "disco_erro")
                        if not primaria:
                            raise

        async def on_give_up(error: Exception) -> None:
            conn = None
            try:
                conn = db.connect(self.db_path)
                db.log_journal(conn, "reconnect_give_up", {"error": str(error)})
            except sqlite3.Error:
                self._folha("sqlite_erro")
                raise
            except OSError:
                self._folha("disco_erro")
                raise
            finally:
                if conn is not None:
                    # close sem mascarar (R22): folha propria; so propaga
                    # sem primaria em curso
                    primaria = sys.exc_info()[0] is not None
                    try:
                        conn.close()
                    except (sqlite3.Error, OSError) as exc:
                        self._folha("sqlite_erro" if isinstance(exc, sqlite3.Error)
                                    else "disco_erro")
                        if not primaria:
                            raise

        policy = ReconnectPolicy(base_delay=1.0, max_delay=60.0, max_attempts=0, jitter="full")
        if self._is_public:
            class PublicPolicy(ReconnectPolicy):
                def should_retry(self, attempt, last_error):
                    if isinstance(last_error, PublicEndpointBlocked):
                        return False
                    return super().should_retry(attempt, last_error)
            policy = PublicPolicy(base_delay=5.0, max_delay=60.0,
                                  max_attempts=PUBLIC_MAX_ATTEMPTS, jitter="none")
        await run_with_reconnect(
            db_path=self.db_path,
            collector_name=PUBLIC_COLLECTOR_KEY if self._is_public else "tick_recorder",
            coro_factory=lambda: self.run_once(),
            policy=policy,
            on_attempt=on_attempt,
            on_success=on_success,
            on_give_up=on_give_up,
            log=self._log,
        )


def main() -> None:
    from engine.bridge import odt_logger

    log = odt_logger.log_erro
    try:
        settings = get_settings()
    except Exception:
        log("coletor_runtime", "config_invalida")
        raise
    
    # Detecta modo público: endpoint público explícito OU variável de ambiente
    # Força modo público se deriv_ws_url for o endpoint público exato
    use_public_mode = settings.deriv_ws_url == 'wss://api.derivws.com/trading/v1/options/ws/public'
    
    if use_public_mode:
        # MODO PÚBLICO: endpoint exato sem app_id, token forçado vazio, apenas R_100
        client = PublicDerivClient(log=log)
        # Força símbolos para apenas R_100 (ignora config/env hostil)
        symbols = ["R_100"]
    else:
        # MODO LEGADO: compatibilidade total com comportamento existente
        client = DerivClient(settings.deriv_ws_url, settings.deriv_app_id,
                             settings.deriv_api_token, log=log)
        symbols = settings.symbols
    
    recorder = TickRecorder(client, settings.database_path, symbols, log=log)

    asyncio.run(recorder.run_forever())


if __name__ == "__main__":
    main()
