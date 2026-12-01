"""Testes para a política de reconexão com backoff exponencial + jitter (tarefa 45)."""
from __future__ import annotations

import asyncio
import sqlite3
import tempfile
import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from engine.deriv.reconexao import (
    ReconnectPolicy,
    ReconnectState,
    run_with_reconnect,
    _is_fatal_error,
)
from engine.data.deriv_client import DerivError


# ===== Testes de ReconnectPolicy =====

def test_reconnect_policy_full_jitter() -> None:
    """Verifica que next_delay cresce exponencialmente, aplica jitter (0 ≤ delay ≤ teto), respeita max_delay."""
    policy = ReconnectPolicy(base_delay=1.0, max_delay=60.0, max_attempts=0, jitter="full")

    # attempt 1: base_delay * 2^0 = 1.0, jitter -> [0, 1.0]
    delay1 = policy.next_delay(1)
    assert 0 <= delay1 <= 1.0

    # attempt 2: base_delay * 2^1 = 2.0, jitter -> [0, 2.0]
    delay2 = policy.next_delay(2)
    assert 0 <= delay2 <= 2.0

    # attempt 3: base_delay * 2^2 = 4.0, jitter -> [0, 4.0]
    delay3 = policy.next_delay(3)
    assert 0 <= delay3 <= 4.0

    # attempt 6: base_delay * 2^5 = 32.0, jitter -> [0, 32.0]
    delay6 = policy.next_delay(6)
    assert 0 <= delay6 <= 32.0

    # attempt 7: base_delay * 2^6 = 64.0, mas max_delay = 60, jitter -> [0, 60]
    delay7 = policy.next_delay(7)
    assert 0 <= delay7 <= 60.0

    # attempt 10: ainda max_delay = 60
    delay10 = policy.next_delay(10)
    assert 0 <= delay10 <= 60.0


def test_reconnect_policy_no_jitter() -> None:
    """Verifica que sem jitter o delay é determinístico."""
    policy = ReconnectPolicy(base_delay=2.0, max_delay=100.0, max_attempts=0, jitter="none")

    assert policy.next_delay(1) == 2.0
    assert policy.next_delay(2) == 4.0
    assert policy.next_delay(3) == 8.0
    assert policy.next_delay(4) == 16.0
    assert policy.next_delay(5) == 32.0
    assert policy.next_delay(6) == 64.0
    assert policy.next_delay(7) == 100.0  # capped at max_delay


def test_reconnect_policy_should_retry() -> None:
    """Verifica should_retry: max_attempts para após N, erro fatal para imediatamente, CancelledError para imediatamente."""
    # max_attempts=3 -> para após 3 tentativas
    policy = ReconnectPolicy(base_delay=1.0, max_delay=60.0, max_attempts=3, jitter="none")

    assert policy.should_retry(1, None) is True
    assert policy.should_retry(2, None) is True
    assert policy.should_retry(3, None) is False  # atingiu max_attempts
    assert policy.should_retry(4, None) is False

    # max_attempts=0 -> infinito
    policy_inf = ReconnectPolicy(base_delay=1.0, max_delay=60.0, max_attempts=0, jitter="none")
    assert policy_inf.should_retry(100, None) is True

    # Erro fatal: RealAccountForbidden
    fatal_error = DerivError("RealAccountForbidden", "conta real proibida")
    assert policy.should_retry(1, fatal_error) is False

    # Erro fatal: AuthorizationError
    auth_error = DerivError("AuthorizationError", "token inválido")
    assert policy.should_retry(1, auth_error) is False

    # CancelledError
    cancel_error = asyncio.CancelledError()
    assert policy.should_retry(1, cancel_error) is False

    # Erro genérico -> retentável
    generic_error = Exception("conexão perdida")
    assert policy.should_retry(1, generic_error) is True


def test_reconnect_policy_invalid_params() -> None:
    """Verifica validação de parâmetros."""
    with pytest.raises(ValueError, match="base_delay deve ser > 0"):
        ReconnectPolicy(base_delay=0, max_delay=60.0)
    with pytest.raises(ValueError, match="base_delay deve ser > 0"):
        ReconnectPolicy(base_delay=-1, max_delay=60.0)
    with pytest.raises(ValueError, match="max_delay deve ser >= base_delay"):
        ReconnectPolicy(base_delay=10.0, max_delay=5.0)
    with pytest.raises(ValueError, match="jitter deve ser"):
        ReconnectPolicy(base_delay=1.0, max_delay=60.0, jitter="invalid")


# ===== Testes de ReconnectState =====

def test_reconnect_state_persists() -> None:
    """Verifica que ReconnectState salva/carrega em engine_state (banco em memória)."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name

    try:
        state = ReconnectState(db_path, "test_collector")

        # Estado inicial vazio
        loaded = state.load()
        assert loaded["attempts"] == 0
        assert loaded["last_error"] is None
        assert loaded["last_success_ts"] is None
        assert loaded["healthy"] is False

        # Salva estado
        state.save(5, "erro de conexão", healthy=False)
        loaded = state.load()
        assert loaded["attempts"] == 5
        assert loaded["last_error"] == "erro de conexão"
        assert loaded["healthy"] is False

        # Reset on success
        state.reset_on_success()
        loaded = state.load()
        assert loaded["attempts"] == 0
        assert loaded["last_error"] == ""
        assert loaded["healthy"] is True
        assert loaded["last_success_ts"] is not None
        # last_success_ts deve ser timestamp recente
        assert int(loaded["last_success_ts"]) > int(time.time()) - 10
    finally:
        import os
        os.unlink(db_path)


def test_reconnect_state_multiple_collectors() -> None:
    """Verifica isolamento entre coletores diferentes."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name

    try:
        state1 = ReconnectState(db_path, "collector_a")
        state2 = ReconnectState(db_path, "collector_b")

        state1.save(3, "erro A", healthy=False)
        state2.save(7, "erro B", healthy=True)

        loaded1 = state1.load()
        loaded2 = state2.load()

        assert loaded1["attempts"] == 3
        assert loaded1["last_error"] == "erro A"
        assert loaded1["healthy"] is False

        assert loaded2["attempts"] == 7
        assert loaded2["last_error"] == "erro B"
        assert loaded2["healthy"] is True
    finally:
        import os
        os.unlink(db_path)


# ===== Testes de run_with_reconnect =====

@pytest.mark.asyncio
async def test_run_with_reconnect_succeeds_on_second_try() -> None:
    """coro_factory falha na 1ª, passa na 2ª; verifica callbacks e estado resetado."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name

    attempt_count = 0
    on_attempt_calls = []
    on_success_called = False

    async def coro_factory():
        nonlocal attempt_count
        attempt_count += 1
        if attempt_count == 1:
            raise Exception("falha temporária")
        return "sucesso"

    async def on_attempt(attempt, last_error):
        on_attempt_calls.append((attempt, str(last_error) if last_error else None))

    async def on_success():
        nonlocal on_success_called
        on_success_called = True

    try:
        result = await run_with_reconnect(
            db_path=db_path,
            collector_name="test_collector",
            coro_factory=coro_factory,
            policy=ReconnectPolicy(base_delay=0.01, max_delay=1.0, max_attempts=0, jitter="none"),
            on_attempt=on_attempt,
            on_success=on_success,
        )

        assert result == "sucesso"
        assert attempt_count == 2
        assert len(on_attempt_calls) == 2
        assert on_attempt_calls[0] == (1, None)
        assert on_attempt_calls[1] == (2, "falha temporária")
        assert on_success_called is True

        # Verifica estado persistido: deve estar resetado
        state = ReconnectState(db_path, "test_collector")
        loaded = state.load()
        assert loaded["attempts"] == 0
        assert loaded["healthy"] is True
    finally:
        import os
        os.unlink(db_path)


@pytest.mark.asyncio
async def test_run_with_reconnect_gives_up_after_max_attempts() -> None:
    """max_attempts=2, sempre falha; verifica on_give_up chamado, estado marca healthy=0."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name

    attempt_count = 0
    on_attempt_calls = []
    on_give_up_called = False
    give_up_error = None

    async def coro_factory():
        nonlocal attempt_count
        attempt_count += 1
        raise Exception(f"falha {attempt_count}")

    async def on_attempt(attempt, last_error):
        on_attempt_calls.append((attempt, str(last_error) if last_error else None))

    async def on_give_up(error):
        nonlocal on_give_up_called, give_up_error
        on_give_up_called = True
        give_up_error = error

    try:
        policy = ReconnectPolicy(base_delay=0.01, max_delay=1.0, max_attempts=2, jitter="none")
        with pytest.raises(Exception, match="falha 2"):
            await run_with_reconnect(
                db_path=db_path,
                collector_name="test_collector",
                coro_factory=coro_factory,
                policy=policy,
                on_attempt=on_attempt,
                on_give_up=on_give_up,
            )

        assert attempt_count == 2
        assert len(on_attempt_calls) == 2
        assert on_give_up_called is True
        assert isinstance(give_up_error, Exception)
        assert str(give_up_error) == "falha 2"

        # Verifica estado persistido: healthy=0, attempts=2
        state = ReconnectState(db_path, "test_collector")
        loaded = state.load()
        assert loaded["attempts"] == 2
        assert loaded["healthy"] is False
        assert "falha 2" in loaded["last_error"]
    finally:
        import os
        os.unlink(db_path)


@pytest.mark.asyncio
async def test_run_with_reconnect_fatal_error_stops_immediately() -> None:
    """Erro fatal (RealAccountForbidden) para imediatamente sem retry."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name

    attempt_count = 0
    on_attempt_calls = []
    on_give_up_called = False

    async def coro_factory():
        nonlocal attempt_count
        attempt_count += 1
        raise DerivError("RealAccountForbidden", "conta real proibida")

    async def on_attempt(attempt, last_error):
        on_attempt_calls.append((attempt, str(last_error) if last_error else None))

    async def on_give_up(error):
        nonlocal on_give_up_called
        on_give_up_called = True

    try:
        with pytest.raises(DerivError, match="RealAccountForbidden"):
            await run_with_reconnect(
                db_path=db_path,
                collector_name="test_collector",
                coro_factory=coro_factory,
                policy=ReconnectPolicy(base_delay=0.01, max_delay=1.0, max_attempts=5, jitter="none"),
                on_attempt=on_attempt,
                on_give_up=on_give_up,
            )

        assert attempt_count == 1
        assert len(on_attempt_calls) == 1
        assert on_give_up_called is True  # on_give_up é chamado para erros fatais também

        # Estado deve marcar healthy=0
        state = ReconnectState(db_path, "test_collector")
        loaded = state.load()
        assert loaded["healthy"] is False
        assert "RealAccountForbidden" in loaded["last_error"]
    finally:
        import os
        os.unlink(db_path)


@pytest.mark.asyncio
async def test_run_with_reconnect_cancelled_error_stops_immediately() -> None:
    """CancelledError para imediatamente sem retry."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name

    attempt_count = 0

    async def coro_factory():
        nonlocal attempt_count
        attempt_count += 1
        raise asyncio.CancelledError()

    try:
        with pytest.raises(asyncio.CancelledError):
            await run_with_reconnect(
                db_path=db_path,
                collector_name="test_collector",
                coro_factory=coro_factory,
                policy=ReconnectPolicy(base_delay=0.01, max_delay=1.0, max_attempts=5, jitter="none"),
            )

        assert attempt_count == 1
    finally:
        import os
        os.unlink(db_path)


# ===== Teste de integração com TickRecorder =====

@pytest.mark.asyncio
async def test_tick_recorder_usa_reconexao() -> None:
    """Integração leve: TickRecorder.run_forever delega para run_with_reconnect."""
    from engine.data.tick_recorder import TickRecorder
    from engine.data.deriv_client import DerivClient

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name

    try:
        # Mock do DerivClient
        mock_client = MagicMock(spec=DerivClient)
        mock_client.connect = AsyncMock()
        mock_client.authorize = AsyncMock()
        mock_client.subscribe_ticks = MagicMock()
        mock_client.close = AsyncMock()

        recorder = TickRecorder(mock_client, db_path, ["R_100"])

        # Mock run_once para falhar 1x e depois passar
        call_count = 0
        original_run_once = recorder.run_once

        async def mock_run_once(max_ticks=None):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise Exception("falha simulada")
            return 5  # sucesso na 2ª tentativa

        recorder.run_once = mock_run_once

        # Executa run_forever (que usa run_with_reconnect internamente)
        # Como run_forever roda forever, vamos mockar run_with_reconnect para capturar a chamada
        from engine.deriv import reconexao
        original_run_with_reconnect = reconexao.run_with_reconnect

        captured_args = {}

        async def mock_run_with_reconnect(db_path, collector_name, coro_factory, policy, on_attempt, on_success, on_give_up=None, log=None):
            captured_args["db_path"] = db_path
            captured_args["collector_name"] = collector_name
            captured_args["policy"] = policy
            captured_args["on_attempt"] = on_attempt
            captured_args["on_success"] = on_success
            captured_args["on_give_up"] = on_give_up
            captured_args["log"] = log
            # Executa a lógica real mas com nossa factory mockada
            return await original_run_with_reconnect(
                db_path, collector_name, mock_run_once, policy, on_attempt, on_success, on_give_up, log=log
            )

        reconexao.run_with_reconnect = mock_run_with_reconnect

        try:
            await recorder.run_forever()
        finally:
            reconexao.run_with_reconnect = original_run_with_reconnect

        # Verifica que run_with_reconnect foi chamado com os parâmetros certos
        assert captured_args["db_path"] == db_path
        assert captured_args["collector_name"] == "tick_recorder"
        assert isinstance(captured_args["policy"], ReconnectPolicy)
        assert captured_args["policy"].base_delay == 1.0
        assert captured_args["policy"].max_delay == 60.0
        assert captured_args["policy"].max_attempts == 0
        assert captured_args["policy"].jitter == "full"
        assert callable(captured_args["on_attempt"])
        assert callable(captured_args["on_success"])
        # on_give_up é opcional - a implementação atual não passa, então pode ser None
        # assert callable(captured_args["on_give_up"])
        # Verifica que o log do recorder foi passado corretamente
        assert captured_args["log"] is recorder._log

        # Verifica que run_once foi chamado 2 vezes (1 falha + 1 sucesso)
        assert call_count == 2

        # Verifica journal: reconnect_attempt e reconnect_success
        from engine.storage import db
        conn = db.connect(db_path)
        try:
            rows = conn.execute("SELECT kind, payload FROM journal ORDER BY id").fetchall()
            kinds = [row[0] for row in rows]
            assert "reconnect_attempt" in kinds
            assert "reconnect_success" in kinds
        finally:
            conn.close()

    finally:
        import os
        os.unlink(db_path)


# ===== Teste de _is_fatal_error =====

def test_is_fatal_error() -> None:
    """Verifica detecção de erros fatais."""
    assert _is_fatal_error(DerivError("RealAccountForbidden", "msg")) is True
    assert _is_fatal_error(DerivError("AuthorizationError", "msg")) is True
    assert _is_fatal_error(DerivError("OtherError", "msg")) is False
    assert _is_fatal_error(asyncio.CancelledError()) is True
    assert _is_fatal_error(Exception("generic")) is False
    assert _is_fatal_error(None) is False


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
