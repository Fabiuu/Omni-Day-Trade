"""Fetchers HTTP reais para o coletor (item b). Cada fetcher tem cooldown
por fonte, timeout e limite de bytes; erro latcha (exceção tipada), nunca
faz loop nem retry por conta própria. Transporte INJETADO: em produção é
urllib com https; em teste é um fake offline. NENHUM agendamento ou chamada
em loop é criado aqui — quem chama decide a cadência, com autorização."""
from __future__ import annotations

import json
import math
import os
import time
import urllib.request
from pathlib import Path

try:
    import fcntl  # noqa: F401 - o atributo fcntl e checado por teste (import sem fcntl)
except ImportError:  # Windows não tem fcntl: o import do módulo NÃO quebra
    fcntl = None
from contextlib import contextmanager

from engine.ops.filelock import FileLockError, file_lock


@contextmanager
def _secao(lock_path):
    """Secao critica do orcamento: o MESMO lock do resto do sistema
    (engine.ops.filelock: fila FIFO + LK_NBLCK em laco curto no Windows, sem a
    fome do LK_LOCK). Sem mecanismo de lock = fail-closed (lock_unavailable)."""
    try:
        with file_lock(lock_path):
            yield
    except FileLockError:
        raise FetchError("lock_unavailable") from None

MAX_BYTES = 2_000_000
DEFAULT_TIMEOUT_S = 15.0
DEFAULT_COOLDOWN_S = 60.0


class FetchError(RuntimeError):
    """Erro tipado de busca: cooldown ativo, timeout, HTTP != 200, tamanho."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Redirect NUNCA é seguido: um 302 poderia levar o header com a chave
    (ex.: X-CMC_PRO_API_KEY) para um host fora do validado."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise FetchError("redirect_refused")


_OPENER = urllib.request.build_opener(_NoRedirect)


def urllib_transport(url: str, timeout_s: float, max_bytes: int,
                     headers: dict | None = None) -> bytes:
    if not isinstance(url, str):
        raise ValueError("url inválida")
    # https obrigatório na rede real; http só para loopback (testes locais)
    if not (url.startswith("https://")
            or url.startswith("http://127.0.0.1")
            or url.startswith("http://localhost")):
        raise ValueError("url https obrigatória")
    h = {"User-Agent": "omnidayt-demo/0.1", "Accept-Encoding": "identity"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    with _OPENER.open(req, timeout=timeout_s) as resp:
        if resp.status != 200:
            raise FetchError(f"http_{resp.status}")
        data = resp.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise FetchError("response_too_large")
    return data


def make_fetcher(url: str, *, kind: str = "json",
                 cooldown_s: float = DEFAULT_COOLDOWN_S,
                 timeout_s: float = DEFAULT_TIMEOUT_S,
                 max_bytes: int = MAX_BYTES,
                 header_provider=None, budget=None,
                 transport=None, clock=time.monotonic):
    """Devolve callable() -> corpo parseado (json) ou texto (text).
    Cooldown: chamadas mais frequentes que cooldown_s falham com FetchError,
    sem esperar e sem loop."""
    if not isinstance(url, str) or not url.startswith("https://"):
        raise ValueError("url https obrigatória")
    for v in (cooldown_s, timeout_s):
        if not math.isfinite(v) or v <= 0:
            raise ValueError("cooldown/timeout inválidos")
    if kind not in ("json", "text"):
        raise ValueError("kind fora do permitido")
    transport = transport or urllib_transport
    state = {"last": None}

    def fetch():
        now = clock()
        if not math.isfinite(now):
            raise ValueError("clock inválido")
        if state["last"] is not None and now - state["last"] < cooldown_s:
            raise FetchError("cooldown_active")
        if budget is not None:
            budget.spend(1)  # fail-closed antes de chamar a rede
        state["last"] = now  # cooldown conta a TENTATIVA: falha também esfria
        headers = header_provider() if header_provider else None
        raw = transport(url, timeout_s, max_bytes, headers)
        if kind == "json":
            try:
                return json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                raise FetchError("invalid_json")
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            raise FetchError("invalid_text")

    return fetch


class CreditBudget:
    """Orçamento mensal de créditos, persistente e fail-closed. Mês novo
    reseta. Arquivo 0600; corrupção = bloqueia gasto, nunca zera em silêncio."""

    def __init__(self, path, monthly_limit: int, *, clock=time.time):
        if type(monthly_limit) is not int or not 1 <= monthly_limit <= 10**9:
            raise ValueError("limite mensal inválido")
        self.path = Path(path)
        self.limit = monthly_limit
        self.clock = clock

    def _month(self) -> str:
        return time.strftime("%Y-%m", time.gmtime(self.clock()))

    @staticmethod
    def _validate(data) -> dict:
        """Formato rígido: {"YYYY-MM": int 0..1e9}. String, negativo, bool ou
        chave fora do padrão = arquivo corrompido (fail-closed, nunca zera)."""
        if not isinstance(data, dict):
            raise FetchError("budget_file_corrupt")
        for key, value in data.items():
            if not (isinstance(key, str) and len(key) == 7 and key[4] == "-"
                    and key[:4].isdigit() and key[5:].isdigit()):
                raise FetchError("budget_file_corrupt")
            if type(value) is not int or not (0 <= value <= 10**9):
                raise FetchError("budget_file_corrupt")
        return data

    def _read_unlocked(self) -> dict:
        if not self.path.exists():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except ValueError:
            raise FetchError("budget_file_corrupt")
        return self._validate(data)

    def _write_unlocked(self, data: dict) -> None:
        """Atômico: tmp 0600 + fsync + replace. Sem truncar o arquivo vivo."""
        tmp = self.path.with_name(self.path.name + ".tmp")
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(data))
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, self.path)

    def spend(self, cost: int) -> int:
        """Gasta sob lock de arquivo (flock): dois processos não gastam o
        mesmo crédito. Read-modify-write inteiro dentro da seção crítica."""
        if type(cost) is not int or not 1 <= cost <= 1000:
            raise ValueError("custo inválido")
        lock_path = self.path.with_name(self.path.name + ".lock")
        with _secao(lock_path):
            data = self._read_unlocked()
            month = self._month()
            used = data.get(month, 0)
            if used + cost > self.limit:
                raise FetchError("budget_exceeded")
            data[month] = used + cost
            for key in list(data):  # guarda só o mês corrente e o anterior
                if key < month[:7] and key != month and len(data) > 2:
                    del data[key]
            self._write_unlocked(data)
            return data[month]

    def _read(self) -> dict:
        lock_path = self.path.with_name(self.path.name + ".lock")
        with _secao(lock_path):
            return self._read_unlocked()

    def remaining(self) -> int:
        return self.limit - int(self._read().get(self._month(), 0))


def default_fetchers(**kwargs) -> dict:
    """Mapa pronto para coletor_fontes.collect. Fonte gratuita:
    FRED VIXCLS (update1 2026-11-30 - termos CBOE revisados: NAO permitem
    uso automatizado/terceiros; VIXCLS e a serie diaria do VIX distribuida
    pelo Federal Reserve Bank of St. Louis, uso livre com citacao).
    Cooldown conservador: 6h para o VIX (1 pregao por dia)."""
    fetchers = {
        # VIXCLS CSV diario: cooldown conservador (1 pregao por dia)
        "vix": make_fetcher(
            "https://fred.stlouisfed.org/graph/fredgraph.csv?id=VIXCLS",
            kind="text", cooldown_s=21_600.0, **kwargs),
    }
    return fetchers
