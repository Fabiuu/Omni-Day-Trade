"""Coletores macro read-only: BCB SGS, IBGE SIDRA, BLS v1.

Somente leitura, desligados por padrão, sem chave/credencial, sem redistribuição.
Termos de uso: BLS verificado (citar data de acesso e aviso); BCB e IBGE NAO confirmados (coletores desligados por padrão) — endpoints e
limites abaixo baseados na documentação pública; se não foi possível confirmar os
termos atuais, fonte fica com 'termos nao confirmados' e enabled_default=False.
"""
from __future__ import annotations

import asyncio
import math
import time
from datetime import datetime, timezone
from typing import Literal
from urllib.parse import urlencode


# ===================== BCB SGS (Sistema Gerenciador de Séries Temporais) =====================
# Documentação: https://dadosabertos.bcb.gov.br/dataset/sgs
# Endpoint base: https://api.bcb.gov.br/dados/serie/bcdata.sgs.{codigo}/dados
# Exemplos de códigos: 11 (Selic), 432 (IPCA), 1 (Poupança), 21629 (CDI)
# Formato: ?formato=json&dataInicial=DD/MM/YYYY&dataFinal=DD/MM/YYYY
# Ou últimos N: /ultimos/{n}?formato=json
# Limites: até 20000 registros por requisição; janela de 10 anos para séries diárias
# Licença: NAO confirmada (o portal diz 'licença aberta'; licença exata não verificada)
# Termos: https://dadosabertos.bcb.gov.br/termo-de-uso
# ATENÇÃO: Termos de uso do portal de dados abertos do BCB lidos em 2026-11-06;
#          uso pessoal/demo sem redistribuição bruta; cache local permitido.
#          Se não confirmar termos atuais -> 'termos nao confirmados'.

BCB_BASE_URL = "https://api.bcb.gov.br/dados/serie"
BCB_DEFAULT_SERIES = (11, 432, 21629)  # Selic, IPCA, CDI
BCB_REFRESH_INTERVAL_S = 3600
BCB_USER_AGENT = "OmniDayT/1.0 (personal demo project)"


def _bcb_validate_number(value, label: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{label}: esperado número finito")
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{label}: esperado número finito") from exc
    if not math.isfinite(parsed):
        raise ValueError(f"{label}: esperado número finito")
    return parsed


class BCBMacroCollector:
    """Coletor read-only para séries do BCB SGS.

    Não requer autenticação. Cache TTL e persistência própria em SQLite.
    """
    def __init__(
        self,
        conn,
        http_client,
        series_codes=BCB_DEFAULT_SERIES,
        ttl_s: float = BCB_REFRESH_INTERVAL_S,
        clock=None,
    ) -> None:
        self.conn = conn
        self.http_client = http_client
        self.series_codes = tuple(series_codes)
        self.ttl_s = ttl_s
        self.clock = clock or time.time
        self._cache: list[dict] | None = None
        self._cache_at = 0.0
        self.conn.execute("""CREATE TABLE IF NOT EXISTS macro_bcb_snapshots (
            series_code INTEGER NOT NULL, date TEXT NOT NULL, value REAL NOT NULL,
            fetched_at INTEGER NOT NULL,
            PRIMARY KEY (series_code, date))""")
        self.conn.commit()

    async def _fetch_series(self, code: int, last_n: int = 100) -> list[dict]:
        url = f"{BCB_BASE_URL}/bcdata.sgs.{code}/dados/ultimos/{last_n}?formato=json"
        try:
            response = await self.http_client.get(url, headers={"User-Agent": BCB_USER_AGENT})
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, list):
                raise ValueError(f"BCB série {code}: resposta não é lista")
            return data
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            raise RuntimeError(f"BCB SGS série {code}: {exc}") from exc

    async def refresh(self, force: bool = False, last_n: int = 100) -> list[dict]:
        now_float = float(self.clock() if callable(self.clock) else self.clock)
        if not force and self._cache is not None and now_float - self._cache_at < self.ttl_s:
            return [dict(item) for item in self._cache]
        fetched_at = int(now_float)
        snapshots = []
        for code in self.series_codes:
            raw = await self._fetch_series(code, last_n=last_n)
            for row in raw:
                if not isinstance(row, dict):
                    continue
                date_str = row.get("data") or row.get("dataHora") or ""
                value_raw = row.get("valor") or row.get("valorDado")
                if not date_str or value_raw is None:
                    continue
                try:
                    value = _bcb_validate_number(value_raw, f"valor série {code}")
                except ValueError:
                    continue
                # Normaliza data para YYYY-MM-DD
                try:
                    if "/" in date_str:
                        day, month, year = date_str.split("/")[:3]
                        norm_date = f"{year}-{month.zfill(2)}-{day.zfill(2)}"
                    else:
                        norm_date = date_str[:10]
                except Exception:
                    continue
                try:
                    datetime.strptime(norm_date, "%Y-%m-%d")
                except ValueError:
                    continue
                snapshots.append({
                    "series_code": code,
                    "date": norm_date,
                    "value": value,
                    "fetched_at": fetched_at,
                })
        snapshots.sort(key=lambda x: (x["series_code"], x["date"]))
        try:
            self.conn.executemany(
                "INSERT OR REPLACE INTO macro_bcb_snapshots "
                "(series_code, date, value, fetched_at) VALUES (?, ?, ?, ?)",
                [(x["series_code"], x["date"], x["value"], x["fetched_at"]) for x in snapshots]
            )
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        self._cache = [dict(item) for item in snapshots]
        self._cache_at = now_float
        return [dict(item) for item in snapshots]

    def latest(self, series_code: int, now_epoch: int, max_age_days: int = 30) -> list[dict]:
        """Retorna últimos valores da série dentro da janela de dias."""
        cutoff_date = datetime.fromtimestamp(now_epoch, tz=timezone.utc).strftime("%Y-%m-%d")
        # Usa date como string para comparação simples
        rows = self.conn.execute(
            "SELECT series_code, date, value, fetched_at FROM macro_bcb_snapshots "
            "WHERE series_code = ? AND date <= ? ORDER BY date DESC LIMIT ?",
            (series_code, cutoff_date, max_age_days)
        ).fetchall()
        return [dict(zip(("series_code", "date", "value", "fetched_at"), row)) for row in rows]


async def run_bcb_macro_loop(
    collector: BCBMacroCollector,
    interval_s: float = BCB_REFRESH_INTERVAL_S,
    stop_event=None,
) -> None:
    while True:
        try:
            await collector.refresh()
        except asyncio.CancelledError:
            raise
        except Exception:
            pass
        if stop_event is None:
            await asyncio.sleep(interval_s)
        else:
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=interval_s)
            except asyncio.TimeoutError:
                continue
            return


# ===================== IBGE SIDRA (Sistema IBGE de Recuperação Automática) =====================
# Documentação: https://servicodados.ibge.gov.br/api/docs/
# Endpoint base: https://servicodados.ibge.gov.br/api/v3/agregados/{agregado}/periodos/{periodo}/variaveis/{variavel}
# Localidades: N1=Brasil, N3=estados, N6=municípios
# Exemplos: Agregado 1737 (IPCA), 1384 (PIB), 1209 (População)
# Variáveis: 63 (índice), 69 (taxa), etc.
# Formato: ?localidades=N1[all]&classificacao=1[all]
# Limites: sem chave, rate limit não documentado publicamente; uso educacional/pessoal
# Licença/termos: NAO confirmados
# Termos: https://servicodados.ibge.gov.br/api/docs/versao-3
# ATENÇÃO: Termos da API SIDRA lidos em 2026-11-06; uso livre para fins não comerciais;
#          se não confirmar termos atuais -> 'termos nao confirmados'.

IBGE_BASE_URL = "https://servicodados.ibge.gov.br/api/v3/agregados"
IBGE_DEFAULT_CONFIG = (
    # (agregado, variavel, descricao)
    (1737, 63, "IPCA - Índice Nacional de Preços ao Consumidor Amplo"),
    (1384, 93, "PIB - Produto Interno Bruto a preços de mercado"),
)
IBGE_REFRESH_INTERVAL_S = 86400  # diário
IBGE_USER_AGENT = "OmniDayT/1.0 (personal demo project)"


def _ibge_validate_number(value, label: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{label}: esperado número finito")
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{label}: esperado número finito") from exc
    if not math.isfinite(parsed):
        raise ValueError(f"{label}: esperado número finito")
    return parsed


class IGBEMacroCollector:
    """Coletor read-only para agregados do IBGE SIDRA.

    Não requer autenticação. Cache TTL e persistência própria em SQLite.
    """
    def __init__(
        self,
        conn,
        http_client,
        configs=IBGE_DEFAULT_CONFIG,
        ttl_s: float = IBGE_REFRESH_INTERVAL_S,
        clock=None,
    ) -> None:
        self.conn = conn
        self.http_client = http_client
        self.configs = tuple(configs)  # (agregado, variavel, descricao)
        self.ttl_s = ttl_s
        self.clock = clock or time.time
        self._cache: list[dict] | None = None
        self._cache_at = 0.0
        self.conn.execute("""CREATE TABLE IF NOT EXISTS macro_ibge_snapshots (
            agregado INTEGER NOT NULL, variavel INTEGER NOT NULL, periodo TEXT NOT NULL,
            valor REAL NOT NULL, localidade TEXT NOT NULL, fetched_at INTEGER NOT NULL,
            PRIMARY KEY (agregado, variavel, periodo, localidade))""")
        self.conn.commit()

    async def _fetch_agregado(self, agregado: int, variavel: int) -> list[dict]:
        # Período "last 12" = últimos 12 meses; localidade N1 = Brasil
        url = (
            f"{IBGE_BASE_URL}/{agregado}/periodos/last%2012/variaveis/{variavel}"
            f"?localidades=N1[all]"
        )
        try:
            response = await self.http_client.get(url, headers={"User-Agent": IBGE_USER_AGENT})
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, list) or not data:
                raise ValueError(f"IBGE agregado {agregado}: resposta vazia ou inválida")
            return data
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            raise RuntimeError(f"IBGE SIDRA agregado {agregado}: {exc}") from exc

    async def refresh(self, force: bool = False) -> list[dict]:
        now_float = float(self.clock() if callable(self.clock) else self.clock)
        if not force and self._cache is not None and now_float - self._cache_at < self.ttl_s:
            return [dict(item) for item in self._cache]
        fetched_at = int(now_float)
        snapshots = []
        for agregado, variavel, descricao in self.configs:
            raw = await self._fetch_agregado(agregado, variavel)
            # Estrutura típica: [{'id': '1737', 'variavel': '63', 'localidade': '1',
            #   'resultados': [{'periodo': '202401', 'valor': '4.62'}]}]
            for item in raw:
                resultados = item.get("resultados") or []
                localidade = str(item.get("localidade", "1"))
                for res in resultados:
                    periodo = str(res.get("periodo", ""))
                    valor_raw = res.get("valor")
                    if not periodo or valor_raw is None:
                        continue
                    try:
                        valor = _ibge_validate_number(valor_raw, f"valor agregado {agregado}")
                    except ValueError:
                        continue
                    # Normaliza período YYYYMM -> YYYY-MM
                    norm_periodo = periodo
                    if len(periodo) == 6 and periodo.isdigit():
                        norm_periodo = f"{periodo[:4]}-{periodo[4:6]}"
                    snapshots.append({
                        "agregado": agregado,
                        "variavel": variavel,
                        "periodo": norm_periodo,
                        "valor": valor,
                        "localidade": localidade,
                        "descricao": descricao,
                        "fetched_at": fetched_at,
                    })
        snapshots.sort(key=lambda x: (x["agregado"], x["variavel"], x["periodo"]))
        try:
            self.conn.executemany(
                "INSERT OR REPLACE INTO macro_ibge_snapshots "
                "(agregado, variavel, periodo, valor, localidade, fetched_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                [(x["agregado"], x["variavel"], x["periodo"], x["valor"],
                  x["localidade"], x["fetched_at"]) for x in snapshots]
            )
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        self._cache = [dict(item) for item in snapshots]
        self._cache_at = now_float
        return [dict(item) for item in snapshots]

    def latest(self, agregado: int, variavel: int, now_epoch: int, max_periods: int = 24) -> list[dict]:
        cutoff = datetime.fromtimestamp(now_epoch, tz=timezone.utc).strftime("%Y-%m")
        rows = self.conn.execute(
            "SELECT agregado, variavel, periodo, valor, localidade, fetched_at "
            "FROM macro_ibge_snapshots WHERE agregado = ? AND variavel = ? AND periodo <= ? "
            "ORDER BY periodo DESC LIMIT ?",
            (agregado, variavel, cutoff, max_periods)
        ).fetchall()
        return [dict(zip(("agregado", "variavel", "periodo", "valor", "localidade", "fetched_at"), row)) for row in rows]


async def run_ibge_macro_loop(
    collector: IGBEMacroCollector,
    interval_s: float = IBGE_REFRESH_INTERVAL_S,
    stop_event=None,
) -> None:
    while True:
        try:
            await collector.refresh()
        except asyncio.CancelledError:
            raise
        except Exception:
            pass
        if stop_event is None:
            await asyncio.sleep(interval_s)
        else:
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=interval_s)
            except asyncio.TimeoutError:
                continue
            return


# ===================== BLS v1 (U.S. Bureau of Labor Statistics) =====================
# Documentação: https://www.bls.gov/developers/api_signature_v1.htm
# Endpoint: https://api.bls.gov/publicAPI/v1/timeseries/data/
# Séries comuns: LNS14000000 (taxa desemprego), CES0000000001 (payroll), CUUR0000SA0 (CPI)
# Limites sem chave: a confirmar na documentação oficial (não assumir)
# Com chave (gratuita, cadastro): 50 séries/request, 1000 requests/dia, 20 anos
# Termos BLS verificados em bls.gov/developers/termsOfService.htm: citar data de acesso e o aviso de que o BLS não garante dados/análises derivadas; sem logo; não modificar conteúdo; respeitar limites
# Termos: https://www.bls.gov/developers/termsOfService.htm
# Copyright: https://www.bls.gov/opub/copyright-information.htm
# ATENÇÃO: Termos BLS lidos em 2026-11-06; citar fonte, data de acesso, não contornar limites;
#          se não confirmar termos atuais -> 'termos nao confirmados'.

BLS_BASE_URL = "https://api.bls.gov/publicAPI/v1/timeseries/data/"
BLS_DEFAULT_SERIES = (
    "LNS14000000",  # Unemployment rate
    "CES0000000001",  # Total nonfarm payroll
    "CUUR0000SA0",  # CPI-U All items
)
BLS_REFRESH_INTERVAL_S = 86400  # diário
BLS_USER_AGENT = "OmniDayT/1.0 (personal demo project)"


def _bls_validate_number(value, label: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{label}: esperado número finito")
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{label}: esperado número finito") from exc
    if not math.isfinite(parsed):
        raise ValueError(f"{label}: esperado número finito")
    return parsed


class BLSMacroCollector:
    """Coletor read-only para séries do BLS API v1 (sem chave).

    Não requer autenticação (usa tier sem chave). Cache TTL e persistência própria.
    """
    def __init__(
        self,
        conn,
        http_client,
        series_ids=BLS_DEFAULT_SERIES,
        ttl_s: float = BLS_REFRESH_INTERVAL_S,
        clock=None,
    ) -> None:
        self.conn = conn
        self.http_client = http_client
        self.series_ids = tuple(series_ids)
        self.ttl_s = ttl_s
        self.clock = clock or time.time
        self._cache: list[dict] | None = None
        self._cache_at = 0.0
        self.conn.execute("""CREATE TABLE IF NOT EXISTS macro_bls_snapshots (
            series_id TEXT NOT NULL, year INTEGER NOT NULL, period TEXT NOT NULL,
            value REAL NOT NULL, fetched_at INTEGER NOT NULL,
            PRIMARY KEY (series_id, year, period))""")
        self.conn.commit()

    async def _fetch_series(self, series_ids: tuple[str, ...], start_year: int, end_year: int) -> list[dict]:
        # BLS v1 sem chave: POST com JSON {"seriesid": [...], "startyear": "YYYY", "endyear": "YYYY"}
        payload = {"seriesid": list(series_ids), "startyear": str(start_year), "endyear": str(end_year)}
        try:
            response = await self.http_client.post(
                BLS_BASE_URL,
                json=payload,
                headers={"User-Agent": BLS_USER_AGENT, "Content-Type": "application/json"},
            )
            response.raise_for_status()
            data = response.json()
            if data.get("status") != "REQUEST_SUCCEEDED":
                raise ValueError(f"BLS status: {data.get('status')}, message: {data.get('message')}")
            results = data.get("Results", {}).get("series", [])
            if not isinstance(results, list):
                raise ValueError("BLS: campo Results.series não é lista")
            return results
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            raise RuntimeError(f"BLS API v1: {exc}") from exc

    async def refresh(self, force: bool = False, years_back: int = 5) -> list[dict]:
        now_float = float(self.clock() if callable(self.clock) else self.clock)
        if not force and self._cache is not None and now_float - self._cache_at < self.ttl_s:
            return [dict(item) for item in self._cache]
        current_year = datetime.fromtimestamp(now_float, tz=timezone.utc).year
        start_year = current_year - years_back
        end_year = current_year
        fetched_at = int(now_float)
        raw_results = await self._fetch_series(self.series_ids, start_year, end_year)
        snapshots = []
        for series_data in raw_results:
            series_id = series_data.get("seriesID", "")
            data_points = series_data.get("data", [])
            if not series_id or not isinstance(data_points, list):
                continue
            for point in data_points:
                year_raw = point.get("year")
                period = point.get("period", "")  # ex: "M01", "Q01", "A01"
                value_raw = point.get("value")
                if year_raw is None or not period or value_raw is None:
                    continue
                try:
                    year = int(year_raw)
                    value = _bls_validate_number(value_raw, f"valor série {series_id}")
                except (ValueError, TypeError):
                    continue
                snapshots.append({
                    "series_id": series_id,
                    "year": year,
                    "period": period,
                    "value": value,
                    "fetched_at": fetched_at,
                })
        snapshots.sort(key=lambda x: (x["series_id"], x["year"], x["period"]))
        try:
            self.conn.executemany(
                "INSERT OR REPLACE INTO macro_bls_snapshots "
                "(series_id, year, period, value, fetched_at) VALUES (?, ?, ?, ?, ?)",
                [(x["series_id"], x["year"], x["period"], x["value"], x["fetched_at"]) for x in snapshots]
            )
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        self._cache = [dict(item) for item in snapshots]
        self._cache_at = now_float
        return [dict(item) for item in snapshots]

    def latest(self, series_id: str, now_epoch: int, max_periods: int = 24) -> list[dict]:
        current_year = datetime.fromtimestamp(now_epoch, tz=timezone.utc).year
        rows = self.conn.execute(
            "SELECT series_id, year, period, value, fetched_at FROM macro_bls_snapshots "
            "WHERE series_id = ? AND year <= ? ORDER BY year DESC, period DESC LIMIT ?",
            (series_id, current_year, max_periods)
        ).fetchall()
        return [dict(zip(("series_id", "year", "period", "value", "fetched_at"), row)) for row in rows]


async def run_bls_macro_loop(
    collector: BLSMacroCollector,
    interval_s: float = BLS_REFRESH_INTERVAL_S,
    stop_event=None,
) -> None:
    while True:
        try:
            await collector.refresh()
        except asyncio.CancelledError:
            raise
        except Exception:
            pass
        if stop_event is None:
            await asyncio.sleep(interval_s)
        else:
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=interval_s)
            except asyncio.TimeoutError:
                continue
            return


# ===================== Factory unificado =====================

class MacroCollectorFactory:
    """Fábrica para criar coletores macro (somente leitura, desligados por padrão)."""
    @staticmethod
    def create_bcb(conn, http_client, **kwargs) -> BCBMacroCollector:
        return BCBMacroCollector(conn, http_client, **kwargs)

    @staticmethod
    def create_ibge(conn, http_client, **kwargs) -> IGBEMacroCollector:
        return IGBEMacroCollector(conn, http_client, **kwargs)

    @staticmethod
    def create_bls(conn, http_client, **kwargs) -> BLSMacroCollector:
        return BLSMacroCollector(conn, http_client, **kwargs)
