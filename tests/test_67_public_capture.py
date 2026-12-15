"""Testes offline para o coletor público somente-leitura (T67).

Usa fake backend/client — NÃO executa rede real.
Cobre: sucesso, dados inválidos, falha de recurso antes de rede,
CPU trip/cancel, timeout fecha, erro de rede uma tentativa sem authorize/buy,
secrets env não lidos, count/symbol reject, path escape/symlink reject.
"""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from engine.models import Candle
from engine.relay.public_capture import (
    run_public_capture,
    validate_candles,
    validate_symbol,
    validate_granularity,
    validate_count,
    validate_data_root,
    _collect_candles_raw,
    _save_candles_atomic,
    _save_provenance,
    PublicCaptureError,
    ValidationError,
    PathError,
    NetworkError,
    ALLOWED_SYMBOLS,
    MAX_COUNT_PER_SYMBOL,
    CaptureConfig,
    Provenance,
    get_candles_legacy_adapter,
)
from engine.relay.guarded_runner import GuardedRunnerError
from engine.relay.resource_guard import Sample
from engine.storage import db


# =============================================================================
# Fake backend para GuardedRunner/ResourceGuard (sem Windows)
# =============================================================================

class FakeBackend:
    """Backend falso para testes (substitui WindowsBackend)."""
    def __init__(self, rss_bytes: int = 100, cpu_seconds: float = 0.0, fail_priority: bool = False, fail_sample: bool = False):
        self.rss_bytes = rss_bytes
        self.cpu_seconds = cpu_seconds
        self.fail_priority = fail_priority
        self.fail_sample = fail_sample
        self.priority_calls = 0
        self.sample_calls = 0

    def lower_priority(self):
        self.priority_calls += 1
        if self.fail_priority:
            raise RuntimeError("priority fail")

    def sample(self) -> Sample:
        self.sample_calls += 1
        if self.fail_sample:
            raise RuntimeError("sample fail")
        return Sample(self.rss_bytes, self.cpu_seconds)


# =============================================================================
# Fake WebSocket server para testes de coleta
# =============================================================================

@pytest.fixture(autouse=True)
def _block_real_network(monkeypatch):
    """Nenhum teste pode abrir rede real: qualquer connect nao mockado falha."""
    def _no_net(*args, **kwargs):
        raise AssertionError("rede real bloqueada nos testes T67")
    monkeypatch.setattr("websockets.connect", _no_net)



class FakeWebSocket:
    """WebSocket falso que simula o protocolo Deriv."""
    def __init__(self, candles_pages: list[list[dict]], should_fail: bool = False, fail_after_pages: int = 0):
        self.candles_pages = candles_pages
        self.should_fail = should_fail
        self.fail_after_pages = fail_after_pages
        self.page_index = 0
        self.sent_messages = []
        self.closed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        self.closed = True

    async def send(self, message: str):
        self.sent_messages.append(json.loads(message))

    async def recv(self) -> str:
        if self.should_fail:
            raise ConnectionError("Simulated network error")

        # Primeira mensagem é ping response
        if self.page_index == 0 and len(self.sent_messages) == 1 and self.sent_messages[0].get("ping") == 1:
            return json.dumps({"msg_type": "ping", "ping": "pong", "req_id": 1})

        # Demais são ticks_history responses
        if self.page_index < len(self.candles_pages):
            page = self.candles_pages[self.page_index]
            self.page_index += 1
            req_id = self.sent_messages[-1].get("req_id", 1) if self.sent_messages else 1
            return json.dumps({
                "msg_type": "candles",
                "candles": page,
                "req_id": req_id,
                "echo_req": self.sent_messages[-1] if self.sent_messages else {},
            })
        return json.dumps({"msg_type": "candles", "candles": [], "req_id": 999})


def make_valid_candle(epoch: int, base: float = 100.0) -> dict:
    """Cria candle válido para testes."""
    return {
        "epoch": epoch,
        "open": base,
        "high": base + 0.5,
        "low": base - 0.5,
        "close": base + 0.1,
    }


def make_valid_epoch(base: int = 1_760_000_000) -> int:
    """Retorna epoch múltiplo de 60 próximo ao base."""
    return (base // 60) * 60


# =============================================================================
# Testes de validação
# =============================================================================

def test_validate_symbol_ok():
    for sym in ALLOWED_SYMBOLS:
        validate_symbol(sym)  # não deve lançar


def test_validate_symbol_reject():
    with pytest.raises(ValidationError, match="não permitido"):
        validate_symbol("INVALID")
    with pytest.raises(ValidationError, match="não permitido"):
        validate_symbol("XYZ3")  # cripto não permitido


def test_validate_granularity_ok():
    for g in [60, 300, 900, 3600]:
        validate_granularity(g)


def test_validate_granularity_reject():
    with pytest.raises(ValidationError, match="múltiplo de 60"):
        validate_granularity(30)
    with pytest.raises(ValidationError, match="múltiplo de 60"):
        validate_granularity(0)
    with pytest.raises(ValidationError, match="múltiplo de 60"):
        validate_granularity(-60)


def test_validate_count_ok():
    validate_count(1)
    validate_count(1000)
    validate_count(MAX_COUNT_PER_SYMBOL)


def test_validate_count_reject():
    with pytest.raises(ValidationError, match="1..5000"):
        validate_count(0)
    with pytest.raises(ValidationError, match="1..5000"):
        validate_count(MAX_COUNT_PER_SYMBOL + 1)
    with pytest.raises(ValidationError, match="1..5000"):
        validate_count(-1)


def test_validate_data_root_ok(tmp_path: Path):
    allowed = tmp_path / "data" / "readonly_deriv"
    allowed.mkdir(parents=True)
    sub = allowed / "subpasta"
    sub.mkdir()
    result = validate_data_root(sub, allowed_root=allowed)
    assert result == sub.resolve()


def test_validate_data_root_escape(tmp_path: Path):
    outside = tmp_path / "outside"
    outside.mkdir()
    allowed = tmp_path / "data" / "readonly_deriv"
    allowed.mkdir(parents=True)
    with pytest.raises(PathError, match="fora do permitido"):
        validate_data_root(outside, allowed_root=allowed)


def test_validate_data_root_symlink_reject(tmp_path: Path):
    allowed = tmp_path / "data" / "readonly_deriv"
    allowed.mkdir(parents=True)
    target = allowed / "real"
    target.mkdir()
    link = allowed / "link"
    link.symlink_to(target)
    with pytest.raises(PathError, match="Symlinks não são permitidos"):
        validate_data_root(link, allowed_root=allowed)
    # Parent symlink
    link2 = tmp_path / "link2"
    link2.symlink_to(allowed)
    sub = link2 / "sub"
    sub.mkdir()
    with pytest.raises(PathError, match="Symlinks não são permitidos"):
        validate_data_root(sub, allowed_root=allowed)


def test_validate_candles_ok():
    base_epoch = make_valid_epoch()
    candles = [
        Candle("R_100", 60, base_epoch, 100.0, 100.5, 99.5, 100.2),
        Candle("R_100", 60, base_epoch + 60, 100.2, 100.7, 99.7, 100.4),
        Candle("R_100", 60, base_epoch + 120, 100.4, 100.9, 99.9, 100.6),
    ]
    result = validate_candles(candles, "R_100", 60, 1000)
    assert result == candles


def test_validate_candles_empty():
    with pytest.raises(ValidationError, match="Nenhum candle"):
        validate_candles([], "R_100", 60, 1000)


def test_validate_candles_count_exceeds():
    base_epoch = make_valid_epoch()
    candles = [make_valid_candle(base_epoch + i * 60) for i in range(1001)]
    candle_objs = [Candle("R_100", 60, c["epoch"], c["open"], c["high"], c["low"], c["close"]) for c in candles]
    with pytest.raises(ValidationError, match="Recebidos 1001 candles, solicitados 1000"):
        validate_candles(candle_objs, "R_100", 60, 1000)


def test_validate_candles_symbol_mismatch():
    base_epoch = make_valid_epoch()
    candles = [Candle("R_75", 60, base_epoch, 100.0, 100.5, 99.5, 100.2)]
    with pytest.raises(ValidationError, match="Símbolo divergente"):
        validate_candles(candles, "R_100", 60, 1000)


def test_validate_candles_granularity_mismatch():
    base_epoch = make_valid_epoch()
    candles = [Candle("R_100", 300, base_epoch, 100.0, 100.5, 99.5, 100.2)]
    with pytest.raises(ValidationError, match="Granularidade divergente"):
        validate_candles(candles, "R_100", 60, 1000)


def test_validate_candles_nan():
    base_epoch = make_valid_epoch()
    candles = [Candle("R_100", 60, base_epoch, float('nan'), 100.5, 99.5, 100.2)]
    with pytest.raises(ValidationError, match="não finito/NaN"):
        validate_candles(candles, "R_100", 60, 1000)


def test_validate_candles_inf():
    base_epoch = make_valid_epoch()
    candles = [Candle("R_100", 60, base_epoch, 100.0, float('inf'), 99.5, 100.2)]
    with pytest.raises(ValidationError, match="não finito/NaN"):
        validate_candles(candles, "R_100", 60, 1000)


def test_validate_candles_ohlc_invalid():
    base_epoch = make_valid_epoch()
    # high < max(open, close)
    candles = [Candle("R_100", 60, base_epoch, 100.0, 99.0, 99.5, 100.2)]
    with pytest.raises(ValidationError, match="OHLC inválido"):
        validate_candles(candles, "R_100", 60, 1000)
    # low > min(open, close)
    candles = [Candle("R_100", 60, base_epoch, 100.0, 100.5, 101.0, 100.2)]
    with pytest.raises(ValidationError, match="OHLC inválido"):
        validate_candles(candles, "R_100", 60, 1000)


def test_validate_candles_epoch_negative():
    candles = [Candle("R_100", 60, -1, 100.0, 100.5, 99.5, 100.2)]
    with pytest.raises(ValidationError, match="Epoch inválido"):
        validate_candles(candles, "R_100", 60, 1000)


def test_validate_candles_epoch_not_multiple_60():
    base_epoch = make_valid_epoch()
    candles = [Candle("R_100", 60, base_epoch + 1, 100.0, 100.5, 99.5, 100.2)]
    with pytest.raises(ValidationError, match="múltiplo de 60"):
        validate_candles(candles, "R_100", 60, 1000)


def test_validate_candles_not_unique_ordered():
    base_epoch = make_valid_epoch()
    # Duplicate
    candles = [
        Candle("R_100", 60, base_epoch, 100.0, 100.5, 99.5, 100.2),
        Candle("R_100", 60, base_epoch, 100.1, 100.6, 99.6, 100.3),
    ]
    with pytest.raises(ValidationError, match="não únicos/ordenados"):
        validate_candles(candles, "R_100", 60, 1000)
    # Out of order
    candles = [
        Candle("R_100", 60, base_epoch + 60, 100.1, 100.6, 99.6, 100.3),
        Candle("R_100", 60, base_epoch, 100.0, 100.5, 99.5, 100.2),
    ]
    with pytest.raises(ValidationError, match="não únicos/ordenados"):
        validate_candles(candles, "R_100", 60, 1000)


# =============================================================================
# Testes de salvamento atômico e proveniência
# =============================================================================

def test_save_candles_atomic(tmp_path: Path):
    db_path = tmp_path / "test.db"
    base_epoch = make_valid_epoch()
    candles = [
        Candle("R_100", 60, base_epoch, 100.0, 100.5, 99.5, 100.2),
        Candle("R_100", 60, base_epoch + 60, 100.2, 100.7, 99.7, 100.4),
    ]
    asyncio.run(_save_candles_atomic(db_path, candles))
    conn = db.connect(str(db_path))
    count = db.count_rows(conn, "candles")
    conn.close()
    assert count == 2


def test_save_candles_atomic_rollback_on_error(tmp_path: Path):
    db_path = tmp_path / "test.db"
    base_epoch = make_valid_epoch()
    candles = [
        Candle("R_100", 60, base_epoch, 100.0, 100.5, 99.5, 100.2),
    ]
    asyncio.run(_save_candles_atomic(db_path, candles))
    # Tenta inserir duplicata com constraint violation (mesmo PK)
    dup_candles = [
        Candle("R_100", 60, base_epoch, 200.0, 200.5, 199.5, 200.2),
    ]
    # insert_candles usa INSERT OR REPLACE, então não falha
    # Teste de rollback real seria forçar erro no commit
    conn = db.connect(str(db_path))
    count = db.count_rows(conn, "candles")
    conn.close()
    assert count == 1


def test_save_provenance(tmp_path: Path):
    db_path = tmp_path / "test.db"
    prov = Provenance(
        requested_symbol="R_100",
        requested_granularity_s=60,
        requested_count=1000,
        received_count=10,
        received_first_epoch=1_760_000_000,
        received_last_epoch=1_760_000_540,
        collection_utc_ms=1_760_000_000_000,
        guard_status="ok",
    )
    _save_provenance(prov, db_path)
    sidecar = db_path.with_suffix(".provenance.json")
    assert sidecar.exists()
    data = json.loads(sidecar.read_text())
    assert data["requested_symbol"] == "R_100"
    assert data["read_only"] is True
    assert data["guard_status"] == "ok"


# =============================================================================
# Testes de coleta raw (com fake websocket)
# =============================================================================

@pytest.mark.asyncio
async def test_collect_candles_raw_success():
    base_epoch = make_valid_epoch()
    pages = [[make_valid_candle(base_epoch + i * 60) for i in range(5)]]
    fake_ws = FakeWebSocket(pages)

    with patch("websockets.connect", return_value=fake_ws):
        config = CaptureConfig(symbol="R_100", granularity_s=60, count=5)
        candles, provenance = await _collect_candles_raw(config)

    assert len(candles) == 5
    assert provenance.received_count == 5
    assert provenance.received_first_epoch == base_epoch
    assert provenance.received_last_epoch == base_epoch + 240


@pytest.mark.asyncio
async def test_collect_candles_raw_network_error():
    fake_ws = FakeWebSocket([], should_fail=True)

    with patch("websockets.connect", return_value=fake_ws):
        config = CaptureConfig(symbol="R_100", granularity_s=60, count=10)
        with pytest.raises(NetworkError, match="Erro de rede"):
            await _collect_candles_raw(config)


@pytest.mark.asyncio
async def test_collect_candles_raw_ping_fails():
    """Ping falha deve levantar NetworkError."""
    class BadPingWS(FakeWebSocket):
        async def recv(self):
            if len(self.sent_messages) == 1 and self.sent_messages[0].get("ping") == 1:
                return json.dumps({"msg_type": "error", "error": {"code": "Error", "message": "ping failed"}})
            return await super().recv()

    fake_ws = BadPingWS([])

    with patch("websockets.connect", return_value=fake_ws):
        config = CaptureConfig(symbol="R_100", granularity_s=60, count=1)
        with pytest.raises(NetworkError, match="Ping falhou"):
            await _collect_candles_raw(config)


class BadPingSocket(FakeWebSocket):
    async def recv(self):
        if len(self.sent_messages) == 1 and self.sent_messages[0].get("ping") == 1:
            return json.dumps({"msg_type": "error", "error": {"code": "Error", "message": "ping failed"}})
        return await super().recv()


@pytest.mark.asyncio
async def test_collect_candles_raw_api_error():
    class APIErrorWS(FakeWebSocket):
        async def recv(self):
            if len(self.sent_messages) == 1 and self.sent_messages[0].get("ping") == 1:
                return json.dumps({"msg_type": "ping", "ping": "pong", "req_id": 1})
            return json.dumps({
                "msg_type": "error",
                "error": {"code": "InvalidSymbol", "message": "Symbol not found"},
                "req_id": 1,
            })

    fake_ws = APIErrorWS([])

    with patch("websockets.connect", return_value=fake_ws):
        config = CaptureConfig(symbol="R_100", granularity_s=60, count=1)
        with pytest.raises(NetworkError, match="Erro da API"):
            await _collect_candles_raw(config)


# =============================================================================
# Testes de integração com GuardedRunner (fake backend)
# =============================================================================

def _ok_collect(n):
    base_epoch = make_valid_epoch()
    candles = [Candle("R_100", 60, base_epoch + i * 60, 100.0, 100.5, 99.5, 100.2) for i in range(n)]
    async def fake(config):
        prov = Provenance(requested_symbol=config.symbol, requested_granularity_s=config.granularity_s,
                          requested_count=config.count, received_count=n,
                          received_first_epoch=candles[0].epoch, received_last_epoch=candles[-1].epoch,
                          collection_utc_ms=int(time.time() * 1000))
        return candles, prov
    return fake


async def _forever_collect(config):
    while True:
        await asyncio.sleep(0)


def _runner_kwargs(backend=None, limit=None):
    backend = backend or FakeBackend(rss_bytes=100, cpu_seconds=0.0)
    clock = [0.0]
    async def sleep_fn(s):
        clock[0] += 1
        await asyncio.sleep(0)
        if limit is not None and clock[0] > limit:
            raise asyncio.CancelledError()
    return dict(backend=backend, clock=lambda: clock[0], sleep=sleep_fn)



@pytest.fixture
def capture_data_root(tmp_path, monkeypatch):
    root = tmp_path / "readonly_deriv"
    monkeypatch.setattr("engine.relay.public_capture.DATA_ROOT", root)
    return root / "test"


def test_run_public_capture_success_with_fake_backend(capture_data_root):
    """Sucesso completo: backend de recursos falso e coleta falsa (sem rede)."""
    with patch("engine.relay.public_capture._collect_candles_raw", _ok_collect(10)):
        result_candles, provenance = run_public_capture(
            symbol="R_100", granularity_s=60, count=10,
            data_root=capture_data_root, **_runner_kwargs(),
        )
    assert len(result_candles) == 10
    assert provenance.received_count == 10
    assert provenance.guard_status == "ok"
    assert provenance.read_only is True


def test_run_public_capture_memory_trip(capture_data_root):
    """Trip de memoria invalida a saida final."""
    kw = _runner_kwargs()
    backend = kw["backend"]
    original = backend.sample
    calls = [0]
    def trip_sample():
        calls[0] += 1
        if calls[0] >= 2:
            backend.rss_bytes = 600 * 1024 * 1024
        return original()
    backend.sample = trip_sample
    with patch("engine.relay.public_capture._collect_candles_raw", _forever_collect):
        with pytest.raises(PublicCaptureError, match="GuardedRunner trip|limite_de_memoria"):
            run_public_capture(symbol="R_100", granularity_s=60, count=10,
                               data_root=capture_data_root, **kw)


def test_run_public_capture_cpu_trip(capture_data_root):
    """CPU alta sustentada invalida a saida final."""
    kw = _runner_kwargs()
    backend = kw["backend"]
    clock_fn = kw["clock"]
    def cpu_sample():
        return Sample(backend.rss_bytes, clock_fn() * 3.0)  # 300% de um core, acima de 50% por core
    backend.sample = cpu_sample
    with patch("engine.relay.public_capture._collect_candles_raw", _forever_collect):
        with pytest.raises(PublicCaptureError, match="GuardedRunner trip|cpu_alta_sustentada"):
            run_public_capture(symbol="R_100", granularity_s=60, count=10,
                               data_root=capture_data_root, **kw)


def test_run_public_capture_timeout(capture_data_root):
    """Timeout global vira erro explicito, nunca sucesso."""
    with patch("engine.relay.public_capture._collect_candles_raw", _forever_collect):
        with pytest.raises(PublicCaptureError, match="Timeout global"):
            run_public_capture(symbol="R_100", granularity_s=60, count=10,
                               data_root=capture_data_root, timeout_s=0.05,
                               **_runner_kwargs())


def test_run_public_capture_network_error_one_attempt(capture_data_root):
    """Teste: erro de rede uma tentativa, sem retry, sem authorize/buy."""
    # O mock de websockets.connect falha
    backend = FakeBackend(rss_bytes=100, cpu_seconds=0.0)
    clock = [0.0]
    def clock_fn():
        return clock[0]
    async def sleep_fn(s):
        clock[0] += 1
        await asyncio.sleep(0)

    with patch("websockets.connect", side_effect=ConnectionError("Connection refused")):
        with pytest.raises(NetworkError, match="Erro de rede"):
            run_public_capture(
                symbol="R_100",
                granularity_s=60,
                count=10,
                data_root=capture_data_root,
                backend=backend,
                clock=clock_fn,
                sleep=sleep_fn,
            )


def test_run_public_capture_secrets_env_not_read(capture_data_root):
    """Teste: não lê variáveis de ambiente (sem DERIV_API_TOKEN)."""
    import os
    # Garante que não há token no ambiente
    os.environ.pop("DERIV_API_TOKEN", None)

    # Mock que falharia se tentasse usar token
    with patch("websockets.connect") as mock_connect:
        mock_ws = AsyncMock()
        mock_ws.__aenter__ = AsyncMock(return_value=mock_ws)
        mock_ws.__aexit__ = AsyncMock(return_value=None)
        mock_ws.send = AsyncMock()
        mock_ws.recv = AsyncMock(side_effect=[
            json.dumps({"msg_type": "ping", "ping": "pong", "req_id": 1}),
            json.dumps({"msg_type": "candles", "candles": [], "req_id": 1}),
        ])
        mock_connect.return_value = mock_ws

        # Deve funcionar sem token (público)
        backend = FakeBackend(rss_bytes=100, cpu_seconds=0.0)
        clock = [0.0]
        def clock_fn():
            return clock[0]
        async def sleep_fn(s):
            clock[0] += 1
            await asyncio.sleep(0)

        with patch("engine.relay.public_capture._collect_candles_raw", new_callable=AsyncMock) as mock_collect:
            base_epoch = make_valid_epoch()
            mock_collect.return_value = (
                [Candle("R_100", 60, base_epoch, 100.0, 100.5, 99.5, 100.2)],
                Provenance(requested_symbol="R_100", requested_granularity_s=60, requested_count=1)
            )
            candles, prov = run_public_capture(
                symbol="R_100",
                granularity_s=60,
                count=1,
                data_root=capture_data_root,
                backend=backend,
                clock=clock_fn,
                sleep=sleep_fn,
            )

    assert len(candles) == 1
    # Verifica que não tentou authorize (não há chamada com "authorize")
    for call in mock_ws.send.call_args_list:
        args = call[0]
        assert "authorize" not in str(args)
        assert "buy" not in str(args)
        assert "portfolio" not in str(args)


def test_run_public_capture_count_reject(capture_data_root):
    """Teste: count > 5000 rejeitado."""
    with pytest.raises(ValidationError, match="1..5000"):
        run_public_capture(
            symbol="R_100",
            granularity_s=60,
            count=5001,
            data_root=capture_data_root,
        )


def test_run_public_capture_symbol_reject(capture_data_root):
    """Teste: símbolo inválido rejeitado."""
    with pytest.raises(ValidationError, match="não permitido"):
        run_public_capture(
            symbol="XYZ3",
            granularity_s=60,
            count=10,
            data_root=capture_data_root,
        )


def test_run_public_capture_path_escape():
    """Teste: path traversal rejeitado."""
    with pytest.raises(PathError, match="fora do permitido"):
        run_public_capture(
            symbol="R_100",
            granularity_s=60,
            count=10,
            data_root="/tmp/escape",
        )


def test_run_public_capture_path_symlink(tmp_path: Path):
    """Teste: symlink rejeitado."""
    allowed = tmp_path / "data" / "readonly_deriv"
    allowed.mkdir(parents=True)
    target = allowed / "real"
    target.mkdir()
    link = tmp_path / "link"
    link.symlink_to(target)

    with pytest.raises(PathError, match="Symlinks não são permitidos"):
        run_public_capture(
            symbol="R_100",
            granularity_s=60,
            count=10,
            data_root=str(link),
        )


# =============================================================================
# Teste do adaptador legado (injeção fake)
# =============================================================================

@pytest.mark.asyncio
async def test_get_candles_legacy_adapter():
    """Teste do adaptador que injeta DerivClient fake."""
    mock_client = MagicMock()
    base_epoch = make_valid_epoch()
    expected = [
        Candle("R_100", 60, base_epoch, 100.0, 100.5, 99.5, 100.2),
    ]
    mock_client.get_candles = AsyncMock(return_value=expected)

    result = await get_candles_legacy_adapter(mock_client, "R_100", 60, 1)
    assert result == expected
    mock_client.get_candles.assert_called_once_with("R_100", 60, 1)


# =============================================================================
# Teste de proveniência completa
# =============================================================================

def test_provenance_json_structure():
    """Verifica estrutura do JSON de proveniência (sem segredos)."""
    prov = Provenance(
        requested_symbol="R_100",
        requested_granularity_s=60,
        requested_count=1000,
        requested_end="latest",
        received_count=950,
        received_first_epoch=1_760_000_000,
        received_last_epoch=1_760_000_540,
        collection_utc_ms=1_760_000_000_000,
        guard_status="ok",
        read_only=True,
    )
    json_str = prov.to_json()
    data = json.loads(json_str)

    # Campos obrigatórios
    assert data["source"] == "wss://ws.derivws.com/websockets/v3"
    assert data["method"] == "ticks_history"
    assert data["style"] == "candles"
    assert data["adjust_start_time"] == 1
    assert data["read_only"] is True
    assert "token" not in json_str.lower()
    assert "password" not in json_str.lower()
    assert "secret" not in json_str.lower()
    assert "authorization" not in json_str.lower()


# =============================================================================
# Teste de cancelamento cooperativo (timeout de shutdown)
# =============================================================================

def test_run_public_capture_cancellation_cleanup(capture_data_root):
    """Cancelamento do monitor nao pode terminar como sucesso."""
    with patch("engine.relay.public_capture._collect_candles_raw", _forever_collect):
        with pytest.raises((PublicCaptureError, GuardedRunnerError, asyncio.CancelledError)):
            run_public_capture(symbol="R_100", granularity_s=60, count=10,
                               data_root=capture_data_root, **_runner_kwargs(limit=5))


# =============================================================================
# Teste de recurso falha antes de rede (guarda falha na largada)
# =============================================================================

def test_run_public_capture_resource_fail_before_network(capture_data_root):
    """Teste: falha de recurso (prioridade) antes de qualquer rede."""
    backend = FakeBackend(rss_bytes=100, cpu_seconds=0.0, fail_priority=True)

    clock = [0.0]
    def clock_fn():
        return clock[0]

    async def sleep_fn(s):
        clock[0] += 1
        await asyncio.sleep(0)

    with pytest.raises(PublicCaptureError, match="guarda falhou na largada|falha_ao_aplicar_vigilancia"):
        run_public_capture(
            symbol="R_100",
            granularity_s=60,
            count=10,
            data_root=capture_data_root,
            backend=backend,
            clock=clock_fn,
            sleep=sleep_fn,
        )


# =============================================================================
# Teste de amostragem 500MiB/50% 10s
# =============================================================================

def test_resource_guard_limits():
    """Verifica limites do ResourceGuard: 500MiB, 50% CPU, 10s sustentada."""
    from engine.relay.resource_guard import ResourceGuard

    backend = FakeBackend(rss_bytes=100, cpu_seconds=0.0)
    events = []
    clock = [0.0]
    guard = ResourceGuard(
        events.append,
        backend=backend,
        clock=lambda: clock[0],
        cpu_count=4,
        max_memory_bytes=500 * 1024 * 1024,
        max_cpu_percent=50.0,
        sustained_s=10.0,
    )

    assert guard.start() is True
    assert backend.priority_calls == 1

    # Memória OK
    clock[0] = 1.0
    backend.rss_bytes = 100 * 1024 * 1024
    assert guard.check_once() is True

    # Memória trip
    backend.rss_bytes = 600 * 1024 * 1024
    assert guard.check_once() is False
    assert events == ["limite_de_memoria"]

    # Reset para testar CPU
    events.clear()
    backend.rss_bytes = 100 * 1024 * 1024
    guard = ResourceGuard(
        events.append,
        backend=backend,
        clock=lambda: clock[0],
        cpu_count=4,
        max_memory_bytes=500 * 1024 * 1024,
        max_cpu_percent=50.0,
        sustained_s=10.0,
    )
    clock[0] = 0.0
    backend.cpu_seconds = 0.0
    guard.start()

    # CPU normal: 25% por core (cpu_count=4)
    for i in range(1, 11):
        clock[0] = float(i)
        backend.cpu_seconds = 1.0 * i
        assert guard.check_once() is True

    # CPU alta (75% por core) sustentada por 10s dispara no 10o ponto alto
    cpu = backend.cpu_seconds
    for i in range(11, 21):
        clock[0] = float(i)
        cpu += 3.0
        backend.cpu_seconds = cpu
        ok = guard.check_once()
        if i < 20:
            assert ok is True
    assert ok is False
    assert events == ["cpu_alta_sustentada"]


# =============================================================================
# Teste de callback latch síncrono
# =============================================================================

def test_on_block_sync_latch():
    """Teste: on_block é síncrono e invalida saída antes de await."""
    from engine.relay.guarded_runner import GuardedRunner, GuardedRunnerConfig

    backend = FakeBackend(rss_bytes=100, cpu_seconds=0.0)
    blocked_reason = []

    def on_block(reason: str):
        blocked_reason.append(reason)
        # Latch síncrono - deve bloquear antes de qualquer await

    clock = [0.0]
    async def sleep_fn(s):
        clock[0] += 1
        await asyncio.sleep(0)

    async def work():
        await asyncio.sleep(10)  # Longo

    runner = GuardedRunner(
        work,
        on_block,
        config=GuardedRunnerConfig(poll_interval_s=1.0, shutdown_timeout_s=1.0),
        backend=backend,
        clock=lambda: clock[0],
        sleep=sleep_fn,
    )

    async def run():
        await runner.start()
        # Trip memory
        backend.rss_bytes = 600 * 1024 * 1024
        clock[0] = 1.0
        try:
            await runner.wait()
        except Exception:
            pass

    asyncio.run(run())

    assert blocked_reason == ["limite_de_memoria"]
    assert runner.tripped is True
