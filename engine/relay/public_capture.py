"""Coletor público somente-leitura de candles da Deriv (público, sem token).

Regras:
- Sem authorize, portfolio, buy — apenas ping e ticks_history (ticks opcional).
- Símbolos conhecidos: R_100, R_75, R_50.
- Default: R_100, granularidade 60s, 1000 candles, máx 5000/symbol/exec.
- Timeout global ≤ 60s, uma conexão, sem retry.
- GuardedRunner: amostragem 500MiB/50% 10s, callback latch síncrono,
  invalida saída final se trip, fecha client await finally/cancel.
- Validação estrita de candles: finitos/sem NaN, OHLC, epoch UTC ≥ 0,
  múltiplo de 60, únicos ordenados, mesmo símbolo/granularidade, count ≤ pedido.
- SQLite atômico (transação + batch insert) após validação total.
- Provenance JSON sidecar sem segredos: endpoint oficial, range pedido/recebido,
  UTC coleta, status guarda, read_only=true.
- Caminho restrito a data/readonly_deriv, sem traversal/symlink.
"""
from __future__ import annotations

import os  # noqa: F401 - contrato de modulo: testes patcham capture.os (monkeypatch.setattr)
import asyncio
import csv
import io
import re
import json
import math
import time
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any

import websockets
from websockets.exceptions import InvalidStatus, WebSocketException

from engine.models import Candle
from engine.ops.durable_json import write_text_durable
from engine.relay.guarded_runner import GuardedRunner, GuardedRunnerConfig, GuardedRunnerError
from engine.storage import db


# Símbolos permitidos (públicos)
ALLOWED_SYMBOLS = frozenset({"R_100", "R_75", "R_50"})
DEFAULT_SYMBOL = "R_100"
DEFAULT_GRANULARITY = 60
DEFAULT_COUNT = 1000
MAX_COUNT_PER_SYMBOL = 5000
GLOBAL_TIMEOUT_S = 60
DERIV_WS_URL = "wss://ws.derivws.com/websockets/v3?app_id=1089"
DATA_ROOT = Path("data") / "readonly_deriv"


class PublicCaptureError(RuntimeError):
    """Erro no coletor público."""
    pass


class ValidationError(PublicCaptureError):
    """Erro de validação de candles."""
    pass


class PathError(PublicCaptureError):
    """Erro de caminho inválido."""
    pass


class NetworkError(PublicCaptureError):
    """Erro de rede (uma tentativa, sem retry)."""
    pass


@dataclass(frozen=True)
class CaptureConfig:
    """Configuração da captura."""
    symbol: str = DEFAULT_SYMBOL
    granularity_s: int = DEFAULT_GRANULARITY
    count: int = DEFAULT_COUNT
    data_root: Path = DATA_ROOT
    ws_url: str = DERIV_WS_URL
    timeout_s: float = GLOBAL_TIMEOUT_S


@dataclass(frozen=True)
class Provenance:
    """Metadados de proveniência (sem segredos)."""
    source: str = "wss://ws.derivws.com/websockets/v3"
    method: str = "ticks_history"
    style: str = "candles"
    adjust_start_time: int = 1
    requested_symbol: str = ""
    requested_granularity_s: int = 0
    requested_count: int = 0
    requested_end: str = "latest"
    received_count: int = 0
    received_first_epoch: int | None = None
    received_last_epoch: int | None = None
    collection_utc_ms: int = 0
    guard_status: str = "ok"
    read_only: bool = True
    guard_trip_reason: str | None = None

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, indent=2)

    def with_updates(self, **kwargs) -> "Provenance":
        """Retorna nova instância com campos atualizados."""
        data = asdict(self)
        data.update(kwargs)
        return Provenance(**data)


def validate_symbol(symbol: str) -> None:
    """Valida se o símbolo é permitido."""
    if symbol not in ALLOWED_SYMBOLS:
        raise ValidationError(
            f"Símbolo '{symbol}' não permitido. Use: {', '.join(sorted(ALLOWED_SYMBOLS))}"
        )


def validate_granularity(granularity_s: int) -> None:
    """Valida granularidade (múltiplo de 60, positivo)."""
    if isinstance(granularity_s, bool) or not isinstance(granularity_s, int) or granularity_s not in {60,120,180,300,600,900,1800,3600,7200,14400,28800,86400}:
        raise ValidationError(
            f"Granularidade deve ser múltiplo de 60 e > 0, recebido: {granularity_s}"
        )


def validate_count(count: int) -> None:
    """Valida contagem (1 a 5000)."""
    if isinstance(count, bool) or not isinstance(count, int) or count <= 0 or count > MAX_COUNT_PER_SYMBOL:
        raise ValidationError(
            f"Count deve ser 1..{MAX_COUNT_PER_SYMBOL}, recebido: {count}"
        )


def validate_data_root(path: Path, allowed_root: Path | None = None) -> Path:
    """Valida e resolve o caminho de dados, restrito a data/readonly_deriv.
    
    Args:
        path: Caminho a validar.
        allowed_root: Raiz permitida (padrão: DATA_ROOT). Para testes, passe tmp_path.
    """
    if allowed_root is None:
        allowed_root = DATA_ROOT
    # Rejeita symlinks primeiro (segurança: evita traversal via symlink)
    if path.is_symlink() or any(p.is_symlink() for p in path.parents):
        raise PathError("Symlinks não são permitidos no caminho de dados.")
    try:
        resolved = path.resolve()
        allowed_resolved = allowed_root.resolve()
        # Verifica se está dentro do root permitido
        resolved.relative_to(allowed_resolved)
    except (ValueError, OSError):
        raise PathError(
            f"Caminho '{path}' fora do permitido. Use subpasta de '{allowed_root}'."
        )
    return resolved


def validate_candles(
    candles: list[Candle],
    symbol: str,
    granularity_s: int,
    requested_count: int,
) -> list[Candle]:
    """Validação estrita dos candles recebidos.

    Regras:
    - Finitos/sem NaN
    - OHLC válido (high >= max(open,close), low <= min(open,close))
    - epoch UTC >= 0, múltiplo de 60
    - Únicos e ordenados (crescente por epoch)
    - Mesmo símbolo e granularidade
    - Count <= solicitado
    Sem round/repair — falha se inválido.
    """
    if not candles:
        raise ValidationError("Nenhum candle recebido.")

    if len(candles) > requested_count:
        raise ValidationError(
            f"Recebidos {len(candles)} candles, solicitados {requested_count}."
        )

    prev_epoch = -1
    for c in candles:
        # Mesmo símbolo
        if c.symbol != symbol:
            raise ValidationError(
                f"Símbolo divergente: esperado '{symbol}', recebido '{c.symbol}'."
            )
        # Mesma granularidade
        if c.granularity_s != granularity_s:
            raise ValidationError(
                f"Granularidade divergente: esperada {granularity_s}s, "
                f"recebida {c.granularity_s}s."
            )
        # Finitos e sem NaN
        for field_name in ("open", "high", "low", "close"):
            val = getattr(c, field_name)
            if isinstance(val, bool) or not isinstance(val, (int,float)) or not math.isfinite(val):
                raise ValidationError(f"Campo {field_name} não finito/NaN: {val}")
        # OHLC válido
        if c.high < max(c.open, c.close) or c.low > min(c.open, c.close):
            raise ValidationError(
                f"OHLC inválido no epoch {c.epoch}: "
                f"O={c.open} H={c.high} L={c.low} C={c.close}"
            )
        # epoch UTC >= 0, múltiplo de 60
        if isinstance(c.epoch, bool) or not isinstance(c.epoch, int) or c.epoch < 0 or c.epoch > 253402300799 or c.epoch % 60 != 0:
            raise ValidationError(
                f"Epoch inválido {c.epoch}: deve ser >= 0 e múltiplo de 60."
            )
        # Único e ordenado
        if c.epoch <= prev_epoch:
            raise ValidationError(
                f"Candles não únicos/ordenados: epoch {c.epoch} <= anterior {prev_epoch}."
            )
        prev_epoch = c.epoch

    return candles


async def _ping(ws: websockets.WebSocketClientProtocol) -> None:
    """Envia ping e espera pong."""
    await ws.send(json.dumps({"ping": 1}))
    resp = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
    if not isinstance(resp, dict) or resp.get("msg_type") != "ping" or resp.get("ping") != "pong":
        raise NetworkError("Ping falhou: resposta inválida.")


async def _fetch_candles_page(
    ws: websockets.WebSocketClientProtocol,
    symbol: str,
    granularity_s: int,
    count: int,
    end: str | int,
) -> list[dict[str, Any]]:
    """Busca uma página de candles via ticks_history."""
    req_id = 1
    await ws.send(json.dumps({
        "ticks_history": symbol,
        "adjust_start_time": 1,
        "count": count,
        "end": end,
        "granularity": granularity_s,
        "style": "candles",
        "req_id": req_id,
    }))
    resp = json.loads(await asyncio.wait_for(ws.recv(), timeout=30))
    if not isinstance(resp, dict) or resp.get("req_id") != req_id:
        raise NetworkError("req_id mismatch na resposta.")
    if "error" in resp:
        err = resp["error"]
        raise NetworkError(f"Erro da API: {err.get('code', '?')}: {err.get('message', '?')}")
    candles = resp.get("candles")
    if resp.get("msg_type") != "candles" or not isinstance(candles, list) or len(candles) > count:
        raise ValidationError("Resposta candles inválida ou count excedido")
    return candles


def parse_wire_candle(item: Any, symbol: str, granularity_s: int) -> Candle:
    if not isinstance(item, dict):
        raise ValidationError("Candle deve ser objeto")
    epoch = item.get("epoch")
    if isinstance(epoch, bool) or not isinstance(epoch, int):
        raise ValidationError("Epoch deve ser inteiro, sem coerção/truncamento")
    prices = {}
    # Public APIs may serialize prices as decimal strings, never bool/NaN/hex.
    decimal = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z")
    for name in ("open", "high", "low", "close"):
        value = item.get(name)
        if isinstance(value, str):
            if len(value) > 64 or not decimal.fullmatch(value):
                raise ValidationError(f"Preço {name} inválido")
            value = float(value)
        if isinstance(value, bool) or not isinstance(value, (int,float)):
            raise ValidationError(f"Preço {name} inválido/não finito")
        try:
            numeric = float(value)
        except (ValueError, OverflowError) as exc:
            raise ValidationError(f"Preço {name} fora de limite") from exc
        if not math.isfinite(numeric):
            raise ValidationError(f"Preço {name} inválido/não finito")
        prices[name] = numeric
    return Candle(symbol=symbol,granularity_s=granularity_s,epoch=epoch,**prices)


async def _collect_candles_raw_inner(
    config: CaptureConfig,
) -> tuple[list[Candle], Provenance]:
    """Coleta candles brutos via WebSocket (uma conexão, sem retry)."""
    provenance = Provenance(
        requested_symbol=config.symbol,
        requested_granularity_s=config.granularity_s,
        requested_count=config.count,
        requested_end="latest",
        collection_utc_ms=int(time.time() * 1000),
    )

    async with websockets.connect(config.ws_url, open_timeout=15, close_timeout=5, max_size=2*1024*1024) as ws:
        # Ping inicial
        await _ping(ws)

        # One bounded request. Never silently sort, deduplicate or truncate data.
        page = await _fetch_candles_page(ws, config.symbol, config.granularity_s, config.count, "latest")
        sorted_candles = [parse_wire_candle(item, config.symbol, config.granularity_s) for item in page]
        validate_candles(sorted_candles, config.symbol, config.granularity_s, config.count)

    # Atualiza proveniência (cria nova instância pois frozen)
    if sorted_candles:
        provenance = provenance.with_updates(
            received_count=len(sorted_candles),
            received_first_epoch=sorted_candles[0].epoch,
            received_last_epoch=sorted_candles[-1].epoch,
        )

    return sorted_candles, provenance


async def _collect_candles_raw(
    config: CaptureConfig,
) -> tuple[list[Candle], Provenance]:
    """Coleta com erros de rede normalizados (sem retry)."""
    try:
        return await _collect_candles_raw_inner(config)
    except PublicCaptureError:
        raise
    except InvalidStatus as exc:
        # Never echo response headers/body/reason or a custom endpoint (may contain secrets).
        status = getattr(getattr(exc, "response", None), "status_code", None)
        status_text = f"; HTTP {status}" if type(status) is int and 100 <= status <= 599 else ""
        endpoint_text = "; host ws.derivws.com; app_id 1089" if config.ws_url == DERIV_WS_URL else ""
        raise NetworkError(f"Erro de rede: InvalidStatus{status_text}{endpoint_text}") from exc
    except (ConnectionError, OSError, asyncio.TimeoutError, WebSocketException) as exc:
        raise NetworkError(f"Erro de rede: {type(exc).__name__}") from exc


async def _save_candles_atomic(
    db_path: Path,
    candles: list[Candle],
) -> None:
    """Salva candles no SQLite atomicamente (transação + batch insert)."""
    conn = db.connect(str(db_path))
    try:
        conn.execute("BEGIN IMMEDIATE")
        db.insert_candles(conn, candles)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _atomic_text(path: Path, write) -> None:
    """Gera o texto em memória e grava de forma durável (tmp único, fsync,
    replace, fsync do dir, lock por arquivo). Sem sobra .capture-*.tmp nova;
    sobras antigas de versões anteriores não são tocadas."""
    if path.is_symlink():
        raise PathError("Arquivo de saída não pode ser symlink")
    buffer = io.StringIO(newline="")
    write(buffer)
    write_text_durable(path, buffer.getvalue())


def _save_provenance(provenance: Provenance, db_path: Path) -> None:
    _atomic_text(db_path.with_suffix(".provenance.json"),lambda stream:stream.write(provenance.to_json()))


def _save_csv(candles: list[Candle], db_path: Path) -> None:
    def write(stream):
        writer=csv.writer(stream)
        writer.writerow(["symbol","granularity_s","epoch","open","high","low","close"])
        writer.writerows((c.symbol,c.granularity_s,c.epoch,c.open,c.high,c.low,c.close) for c in candles)
    _atomic_text(db_path.with_suffix(".csv"),write)


async def _work_capture(
    config: CaptureConfig,
    provenance_holder: list[Provenance],  # lista mutável para capturar resultado
    result_holder: list[list[Candle]],    # lista mutável para capturar candles
    error_holder: list[Exception],        # lista mutável para capturar erro
) -> None:
    """Trabalho da captura (executado dentro do GuardedRunner)."""
    try:
        # Validações prévias
        validate_symbol(config.symbol)
        validate_granularity(config.granularity_s)
        validate_count(config.count)
        data_root = validate_data_root(config.data_root)
        data_root.mkdir(parents=True, exist_ok=True)

        db_path = data_root / f"candles_{config.symbol}_{config.granularity_s}s.db"

        for output in (db_path, db_path.with_suffix(".csv"), db_path.with_suffix(".provenance.json")):
            if output.is_symlink():
                raise PathError("Arquivo de saída não pode ser symlink")
        # Coleta raw
        candles, provenance = await asyncio.wait_for(
            _collect_candles_raw(config),
            timeout=config.timeout_s,
        )

        # Validação estrita
        candles = validate_candles(candles, config.symbol, config.granularity_s, config.count)

        # Salva atomicamente
        await _save_candles_atomic(db_path, candles)

        _save_csv(candles, db_path)

        # Salva proveniência
        _save_provenance(provenance, db_path)

        # Captura resultados
        result_holder.append(candles)
        provenance_holder.append(provenance)

    except asyncio.TimeoutError:
        error_holder.append(NetworkError(f"Timeout global de {config.timeout_s}s excedido."))
    except PublicCaptureError:
        raise
    except Exception as exc:
        error_holder.append(PublicCaptureError(f"Erro inesperado: {exc}"))


def run_public_capture(
    symbol: str = DEFAULT_SYMBOL,
    granularity_s: int = DEFAULT_GRANULARITY,
    count: int = DEFAULT_COUNT,
    data_root: Path | str = DATA_ROOT,
    ws_url: str = DERIV_WS_URL,
    timeout_s: float = GLOBAL_TIMEOUT_S,
    *,
    # Injeção para testes (fake backend/client)
    backend=None,
    clock=time.monotonic,
    sleep=asyncio.sleep,
) -> tuple[list[Candle], Provenance]:
    """Executa a captura pública com GuardedRunner.

    Retorna (candles, provenance).
    Lança PublicCaptureError em falha (validação, rede, guarda, timeout).
    """
    if isinstance(timeout_s,bool) or not isinstance(timeout_s,(int,float)) or not math.isfinite(timeout_s) or not 0 < timeout_s <= 60:
        raise ValidationError("timeout deve ser finito entre 0 e 60s")
    if ws_url != DERIV_WS_URL:
        raise ValidationError("Apenas endpoint público oficial permitido")
    config = CaptureConfig(
        symbol=symbol,
        granularity_s=granularity_s,
        count=count,
        data_root=Path(data_root),
        ws_url=ws_url,
        timeout_s=timeout_s,
    )

    # Validations FIRST - before GuardedRunner (so they work without backend)
    validate_symbol(config.symbol)
    validate_granularity(config.granularity_s)
    validate_count(config.count)
    data_root_path = validate_data_root(config.data_root)
    data_root_path.mkdir(parents=True, exist_ok=True)

    # Holders mutáveis para capturar resultados do trabalho assíncrono
    provenance_holder: list[Provenance] = []
    result_holder: list[list[Candle]] = []
    error_holder: list[Exception] = []

    # Callback de bloqueio síncrono (latch)
    def on_block(reason: str) -> None:
        # Invalida saída final se trip
        result_holder.clear()
        provenance_holder.clear()
        # Guarda razão no provenance se já existir
        if provenance_holder:
            prov = provenance_holder[0]
            provenance_holder[0] = prov.with_updates(
                guard_status="tripped",
                guard_trip_reason=reason
            )

    async def work() -> None:
        await _work_capture(config, provenance_holder, result_holder, error_holder)

    runner = GuardedRunner(
        work,
        on_block,
        config=GuardedRunnerConfig(poll_interval_s=1.0, shutdown_timeout_s=5.0),
        backend=backend,
        clock=clock,
        sleep=sleep,
    )

    async def _run() -> tuple[list[Candle], Provenance]:
        started = await runner.start()
        if not started:
            raise PublicCaptureError("GuardedRunner não iniciou (guarda falhou na largada).")
        try:
            await runner.wait()
        except GuardedRunnerError as exc:
            # Se já tem erro capturado, usa ele
            if error_holder:
                raise error_holder[0]
            raise PublicCaptureError(f"GuardedRunner trip: {exc}")
        if error_holder:
            raise error_holder[0]
        if not result_holder:
            raise PublicCaptureError("Captura falhou sem resultado nem erro explícito.")
        return result_holder[0], provenance_holder[0]

    return asyncio.run(_run())


# Alias para compatibilidade com DerivClient.get_candles (adaptador injeção fake)
async def get_candles_legacy_adapter(
    client: Any,
    symbol: str,
    granularity_s: int,
    count: int,
) -> list[Candle]:
    """Adaptador que usa DerivClient.get_candles legado como fake para testes.

    Não lê env, não faz authorize, não usa token. Apenas delega ao client injetado.
    """
    return await client.get_candles(symbol, granularity_s, count)
