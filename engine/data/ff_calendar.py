"""Calendário FF: contexto DEMO, atualização explícita e fallback auditável."""
from __future__ import annotations

import asyncio
import json
import math
import os
import re
import tempfile
import time
from pathlib import Path
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

FF_CALENDAR_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
VALID_CURRENCIES = frozenset("USD EUR GBP JPY CAD CHF AUD NZD CNY All".split())
VALID_IMPACTS = frozenset(("High", "Medium", "Low", "Holiday"))
MAX_PAYLOAD_BYTES = 1_048_576
MAX_EVENTS = 2000
MIN_TTL_S = 3600.0


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("Número finito obrigatório")
    try:
        value = float(value)
    except (OverflowError, ValueError):
        raise ValueError("Número fora do limite") from None
    if not math.isfinite(value):
        raise ValueError("Número não finito")
    return value


def _week(epoch):
    dt = datetime.fromtimestamp(_number(epoch), timezone.utc).astimezone(ZoneInfo("America/New_York"))
    start = dt.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=(dt.weekday()+1) % 7)
    return start.timestamp(), (start + timedelta(days=7)).timestamp()


def parse_ff_calendar(payload, as_of_epoch):
    """Sem feed válido da semana atual, retorna None, nunca inventa eventos."""
    try:
        start, end = _week(as_of_epoch)
        if not isinstance(payload, (str, bytes)):
            return None
        raw = payload.encode("utf-8") if isinstance(payload, str) else payload
        if len(raw) > MAX_PAYLOAD_BYTES:
            return None
        data = json.loads(raw)
        if not isinstance(data, list) or not 0 < len(data) <= MAX_EVENTS:
            return None
        result = []
        for row in data:
            keys = ("title", "country", "date", "impact", "forecast", "previous")
            if not isinstance(row, dict) or not all(isinstance(row.get(k), str) for k in keys):
                return None
            if not row["title"].strip() or row["country"] not in VALID_CURRENCIES or row["impact"] not in VALID_IMPACTS:
                return None
            dt = datetime.fromisoformat(row["date"])
            if dt.tzinfo is None or dt.utcoffset() is None:
                return None
            epoch = dt.astimezone(timezone.utc).timestamp()
            if not start <= epoch < end:
                return None
            result.append(dict(title=row["title"], currency=row["country"], epoch=epoch,
                               impact=row["impact"], forecast=row["forecast"], previous=row["previous"],
                               sourceURL=FF_CALENDAR_URL, source="forex_factory"))
        return result
    except Exception:
        return None


class FFCalendarRuntime:
    """Um pedido/hora, sem scheduler; cache anterior nunca recebe timestamp novo no erro."""
    def __init__(self, http_client, *, ttl_s, timeout_s, clock=time.monotonic, utc_clock=time.time,
                 cache_path=None):
        self._ttl_s = _number(ttl_s)
        self._timeout_s = _number(timeout_s)
        if self._ttl_s < MIN_TTL_S or not 0 < self._timeout_s <= 60:
            raise ValueError("TTL >=3600 e timeout entre 0 e 60 obrigatórios")
        if not callable(clock) or not callable(utc_clock):
            raise TypeError("Relógios devem ser funções")
        if cache_path is not None and not isinstance(cache_path, (str, os.PathLike)):
            raise ValueError("invalid_cache_path")
        self._clock, self._utc_clock, self._http_client = clock, utc_clock, http_client
        self._cache_path = Path(cache_path) if cache_path is not None else None
        self._last_seen = None
        self._last_utc_seen = None
        self._data = self._cached_at = self._cached_utc_at = self._last_attempt = None
        self._busy = self._failed = False
        self._times()
        self._load_cache()

    def _read_cache_file(self):
        try:
            raw = json.loads(self._cache_path.read_text(encoding='utf-8'))
            return raw if isinstance(raw, dict) else None
        except Exception:
            return None

    def _load_cache(self):
        # Snapshot datado em disco, compartilhado entre processos (scan/ciclo).
        # Revalidado pelo parse oficial; fetched_utc original NUNCA e alterado.
        # last_attempt_utc em disco vale para TODOS os processos (1 req/h
        # global, inclusive em falhas), nao so para esta instancia.
        if self._cache_path is None:
            return
        try:
            raw = self._read_cache_file()
            if raw is None:
                return
            mono, utc = self._times()
            try:
                last_attempt_utc = _number(raw.get('last_attempt_utc'))
            except Exception:
                last_attempt_utc = None
            if last_attempt_utc is not None and 0 <= utc - last_attempt_utc < 86400:
                self._last_attempt = mono - (utc - last_attempt_utc)
            try:
                fetched_utc = _number(raw['fetched_utc'])
            except Exception:
                return
            payload = raw['payload']
            if not isinstance(payload, str):
                return
            if not 0 <= utc - fetched_utc < 86400 or _week(utc) != _week(fetched_utc):
                return
            parsed = parse_ff_calendar(payload, utc)
            if parsed is None:
                return
            self._data = parsed
            self._cached_utc_at = fetched_utc
            self._cached_at = mono - (utc - fetched_utc)
            if self._last_attempt is None:
                self._last_attempt = self._cached_at
        except Exception:
            return

    def _atomic_write_json(self, path, record):
        body = json.dumps(record, ensure_ascii=False, allow_nan=False)
        fd, temp = tempfile.mkstemp(prefix='.ffcache-', suffix='.tmp',
                                    dir=str(path.parent))
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as target:
                target.write(body)
                target.flush()
                os.fsync(target.fileno())
            last = None
            for delay in (0, 0.1, 0.2, 0.3):
                if delay:
                    time.sleep(delay)
                try:
                    os.replace(temp, str(path))
                    last = None
                    break
                except PermissionError as exc:
                    last = exc
            if last is not None:
                raise last
        finally:
            try:
                os.unlink(temp)
            except OSError:
                pass

    def _write_cache(self, *, fetched_utc, payload, attempt_utc):
        if self._cache_path is None:
            return
        try:
            path = self._cache_path
            if path.is_symlink() or path.parent.is_symlink():
                return
            path.parent.mkdir(parents=True, exist_ok=True)
            self._atomic_write_json(path, {'fetched_utc': fetched_utc,
                                           'payload': payload,
                                           'last_attempt_utc': attempt_utc})
        except Exception:
            return

    def _claim_attempt(self, utc):
        # Lock simples por arquivo (O_EXCL) + marcador last_attempt_utc em
        # disco: garante 1 req/h GLOBAL entre processos, cobrindo falhas e
        # concorrencia. Sem lock em 5s: alguem esta buscando -> nao buscar.
        # FAIL-CLOSED (Driver 17:21): falha ao criar a trava (OSError de
        # diretorio/permissao) ou ao persistir o marcador last_attempt NUNCA
        # autoriza o fetch — sem marcador gravado o 1 req/h global nao vale.
        lock = str(self._cache_path) + '.lock'
        fd = None
        try:
            for _ in range(50):
                try:
                    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                    break
                except FileExistsError:
                    time.sleep(0.1)
                except OSError:
                    return False
            if fd is None:
                return False
            raw = self._read_cache_file() or {}
            try:
                la = _number(raw.get('last_attempt_utc'))
            except Exception:
                la = None
            if la is not None and 0 <= utc - la < 3600:
                return False
            raw['last_attempt_utc'] = utc
            self._atomic_write_json(self._cache_path, raw)
            return True
        except Exception:
            return False
        finally:
            if fd is not None:
                os.close(fd)
                try:
                    os.unlink(lock)
                except OSError:
                    pass

    def _times(self):
        mono, utc = _number(self._clock()), _number(self._utc_clock())
        _week(utc)
        if mono < 0 or (self._last_seen is not None and mono < self._last_seen):
            raise ValueError("Relógio monotônico inválido")
        if self._last_utc_seen is not None and utc < self._last_utc_seen:
            raise ValueError("Relógio UTC retrocedeu")
        self._last_seen, self._last_utc_seen = mono, utc
        return mono, utc

    def get(self):
        try:
            mono, utc = self._times()
            if self._data is None:
                return None
            age = max(mono-self._cached_at, utc-self._cached_utc_at)
            if age < 0 or age >= 86400 or _week(utc) != _week(self._cached_utc_at):
                return None
            result = deepcopy(self._data)
            source = "stale_cache" if self._failed or age >= self._ttl_s else "forex_factory"
            for event in result:
                event["source"] = source
            return result
        except Exception:
            return None

    async def refresh(self):
        try:
            mono, _ = self._times()
        except Exception:
            return None
        if self._busy:
            return None
        if self._last_attempt is not None and mono-self._last_attempt < 3600:
            return self.get()
        if self._cache_path is not None:
            _, utc_now = self._times()
            if not self._claim_attempt(utc_now):
                return self.get()
            mono, _ = self._times()
        self._busy, self._last_attempt = True, mono
        try:
            async def fetch():
                response = await self._http_client.get(FF_CALENDAR_URL)
                response.raise_for_status()
                return response.text
            payload = await asyncio.wait_for(fetch(), timeout=self._timeout_s)
            after, utc = self._times()
            parsed = parse_ff_calendar(payload, utc)
            if parsed is None:
                raise ValueError("Feed indisponível")
            self._data, self._cached_at, self._cached_utc_at = parsed, after, utc
            self._failed = False
            self._write_cache(fetched_utc=utc, payload=payload, attempt_utc=utc)
            return deepcopy(parsed)
        except asyncio.CancelledError:
            self._failed = True
            raise
        except Exception:
            self._failed = True
            return self.get()
        finally:
            self._busy = False

    async def refresh_wait(self, max_wait_s=12.0):
        # decisão registrada (item A): refresh() devolve None na hora se
        # outro pedido esta em voo; os pares seguintes liam get()=None e
        # caiam em calendar_unknown. Aqui o chamador ESPERA o pedido em
        # voo terminar, com teto de tempo (nunca trava a fila); depois
        # delega a refresh() (1 req/h e demais regras intactos).
        try:
            teto = _number(max_wait_s)
        except Exception:
            teto = 12.0
        if not 0 <= teto <= 60:
            teto = 12.0
        fim = time.monotonic() + teto
        while self._busy and time.monotonic() < fim:
            await asyncio.sleep(0.05)
        if self._busy:
            return None
        return await self.refresh()


def high_impact_window(events, symbol, as_of_epoch, *, before_min, after_min):
    """Contexto puro opcional: abstenção não autoriza nenhuma ordem."""
    try:
        if not isinstance(events, list) or not events:
            return None
        if not isinstance(symbol, str) or re.fullmatch(r"frx[A-Z]{6}", symbol) is None:
            return None
        base, quote = symbol[3:6], symbol[6:9]
        if base == quote or base not in VALID_CURRENCIES or quote not in VALID_CURRENCIES:
            return None
        now, before, after = _number(as_of_epoch), _number(before_min), _number(after_min)
        if before < 0 or after < 0:
            return None
        before, after = _number(before*60), _number(after*60)
        start, end = _week(now)
        matching = []
        for event in events:
            if not isinstance(event, dict):
                return None
            for key in ("title", "currency", "impact", "forecast", "previous", "sourceURL", "source"):
                if not isinstance(event.get(key), str):
                    return None
            if (not event["title"].strip() or event["currency"] not in VALID_CURRENCIES
                    or event["impact"] not in VALID_IMPACTS or event["sourceURL"] != FF_CALENDAR_URL
                    or event["source"] not in ("forex_factory", "stale_cache")):
                return None
            epoch = _number(event.get("epoch"))
            if not start <= epoch < end:
                return None
            if (event["impact"] == "High" and event["currency"] in (base, quote, "All")
                    and epoch-before <= now <= epoch+after):
                matching.append(deepcopy(event))
        return {"abstain": bool(matching), "matching_events": matching}
    except Exception:
        return None
