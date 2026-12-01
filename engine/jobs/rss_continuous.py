"""Runner contínuo de RSS: encadeia rodadas limitadas do NewsRuntime até parada.

Só coleta das fontes do registro aprovado; sem modelos, sem ordens, sem fontes
novas. Continuidade de coleta NÃO é evidência de operação, lucro ou frescor de
mercado: o frescor por fonte é o status JSON do NewsRuntime, validado por
ecosystem_health.

Parada controlada: um arquivo-stop (ou predicate injetado) encerra a rodada em
curso via NewsRuntime.should_stop (checado entre fontes, não só entre rodadas),
fecha recursos e registra o motivo. Erros de rodada usam backoff crescente com
teto e latcham após max_consecutive_errors — nunca loop apertado em falha.
Entre rodadas roda a recuperação local (rss_recovery): crash anterior,
quarentena, retenção e destrave limitado de falhas transitórias.

Ledger local runner_rounds: cada rodada abre linha com started_at; uma linha
com finished_at NULL é a prova local de interrupção (crash/kill), nunca
reescrita como sucesso.
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from pathlib import Path

from engine.jobs import rss_recovery
from engine.jobs.news_runtime import NewsRuntime

SCHEMA = "omnidayt.rss_continuous.v1"
# Motivos de parada do NewsRuntime que exigem operador; o runner não contorna.
# rss_limit é terminal porque ru_maxrss é marca d'água alta do processo: não
# desce nunca, então reabrir rodada seria loop apertado garantido (achado do
# dev A).
TERMINAL_STOP_REASONS = frozenset({
    "db_limit", "row_limit", "disk_free_guard", "all_sources_latched",
    "rss_limit",
})
DEFAULT_LEDGER_MAX_AGE_S = 30 * 86400
DEFAULT_LEDGER_MAX_ROWS = 1000
MAX_CONSECUTIVE_ERRORS = 5
ERROR_BACKOFF_BASE_S = 60.0
ERROR_BACKOFF_MAX_S = 900.0


def _atomic_write(path: Path, payload: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    tmp.replace(path)


class ContinuousRssRunner:
    def __init__(self, db, status_path, report_path, *, stop_file=None,
                 clock=time.time, monotonic=time.monotonic,
                 include_batch_two=False, include_geopolitics=False,
                 runtime_factory=NewsRuntime, recovery=rss_recovery.recover,
                 max_consecutive_errors=MAX_CONSECUTIVE_ERRORS,
                 backoff_base_s=ERROR_BACKOFF_BASE_S,
                 backoff_max_s=ERROR_BACKOFF_MAX_S,
                 stale_after_s=rss_recovery.DEFAULT_STALE_AFTER_S,
                 ledger_max_age_s=DEFAULT_LEDGER_MAX_AGE_S,
                 ledger_max_rows=DEFAULT_LEDGER_MAX_ROWS,
                 rss_kb=None):
        self.db = Path(db)
        self.status_path = Path(status_path)
        self.report_path = Path(report_path)
        for path in (self.db, self.status_path, self.report_path):
            if path.is_symlink():
                raise ValueError("caminho symlink recusado")
        if not self.db.parent.is_dir():
            raise ValueError("diretório do banco inexistente")
        self.stop_file = Path(stop_file) if stop_file is not None else None
        self.clock = clock
        self.monotonic = monotonic
        self.include_batch_two = include_batch_two
        self.include_geopolitics = include_geopolitics
        self.runtime_factory = runtime_factory
        self.recovery = recovery
        if type(max_consecutive_errors) is not int or not 1 <= max_consecutive_errors <= 100:
            raise ValueError("max_consecutive_errors inteiro 1..100")
        for value in (backoff_base_s, backoff_max_s):
            if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
                raise ValueError("backoff inválido")
        if type(ledger_max_age_s) is not int or ledger_max_age_s < 86400:
            raise ValueError("ledger_max_age_s inteiro >= 86400")
        if type(ledger_max_rows) is not int or not 100 <= ledger_max_rows <= 1000000:
            raise ValueError("ledger_max_rows inteiro 100..1000000")
        self.ledger_max_age_s = ledger_max_age_s
        self.ledger_max_rows = ledger_max_rows
        # Medidor de RSS repassado ao NewsRuntime (testes); None = pico real.
        self.rss_kb = rss_kb
        self.max_consecutive_errors = max_consecutive_errors
        self.backoff_base_s = float(backoff_base_s)
        self.backoff_max_s = float(backoff_max_s)
        self.stale_after_s = stale_after_s
        self.active = False
        self.latched = False
        self.rounds = 0
        self.consecutive_errors = 0
        self.stop_reason = None
        self.last_stop_reason = None
        self.last_error_class = None
        self.last_recovery = None
        self.last_sources = {}

    def _stop_requested(self) -> bool:
        return self.stop_file is not None and self.stop_file.is_file()

    def _ledger_start(self, conn, now: int) -> int:
        cursor = conn.execute(
            "INSERT INTO runner_rounds(started_at) VALUES(?)", (now,))
        conn.commit()
        return cursor.lastrowid

    def _ledger_finish(self, conn, rowid, now: int, stop_reason: str,
                       state: dict | None) -> None:
        ok = latched = 0
        if state:
            for entry in state.values():
                status = str(entry.get("status", ""))
                ok += status == "ok"
                latched += status.startswith("latched_")
        items = conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='source_items'"
        ).fetchone()[0]
        total = None
        if items:
            total = conn.execute("SELECT COUNT(*) FROM source_items").fetchone()[0]
        conn.execute(
            "UPDATE runner_rounds SET finished_at=?, stop_reason=?, sources_ok=?,"
            "sources_latched=?, items_total=? WHERE id=?",
            (now, stop_reason, ok, latched, total, rowid))
        self._ledger_prune(conn, now)
        conn.commit()

    def _ledger_prune(self, conn, now: int) -> None:
        """Poda rodadas ENCERRADAS do ledger, por idade e por quantidade.

        Linhas com finished_at NULL (prova local de crash/kill) nunca são
        podadas. Sem a poda, o ledger cresceria sem teto dentro do mesmo
        banco limitado a 32 MiB pelo guard do NewsRuntime (achado do dev A).
        """
        cutoff = now - self.ledger_max_age_s
        conn.execute(
            "DELETE FROM runner_rounds WHERE finished_at IS NOT NULL"
            " AND finished_at < ?", (cutoff,))
        overflow = conn.execute(
            "SELECT COUNT(*) FROM runner_rounds WHERE finished_at IS NOT NULL"
        ).fetchone()[0] - self.ledger_max_rows
        if overflow > 0:
            conn.execute(
                "DELETE FROM runner_rounds WHERE id IN ("
                "SELECT id FROM runner_rounds WHERE finished_at IS NOT NULL"
                " ORDER BY id ASC LIMIT ?)", (overflow,))

    def report(self) -> dict:
        now = int(self.clock())
        sources = {}
        for name, entry in self.last_sources.items():
            success = entry.get("last_success")
            age = now - success if type(success) is int and success <= now else None
            sources[name] = dict(status=entry.get("status", "unknown"),
                                 last_success_age_s=age)
        payload = dict(
            schema=SCHEMA, checked_at=now, active=self.active,
            latched=self.latched, rounds=self.rounds,
            consecutive_errors=self.consecutive_errors,
            last_error_class=self.last_error_class,
            last_round_stop_reason=self.last_stop_reason,
            stop_reason=self.stop_reason, sources=sources,
            last_recovery=self.last_recovery,
            sources_scope="approved_registry_sources_only",
            orders=False, model_calls=False, trades=False,
            continuity_is_collection_only=True,
            continuity_is_not_trading_evidence=True)
        _atomic_write(self.report_path, payload)
        return payload

    async def run(self, client, *, sleep=asyncio.sleep, context_output=None,
                  max_rounds=None) -> dict:
        """Loop contínuo. max_rounds limita para teste/operação manual; None =
        até parada (stop file, motivo terminal ou latch por erros)."""
        if max_rounds is not None and (
                type(max_rounds) is not int or not 1 <= max_rounds <= 100000):
            raise ValueError("max_rounds inteiro 1..100000")
        self.active = True
        conn = sqlite3.connect(str(self.db))
        conn.execute(
            "CREATE TABLE IF NOT EXISTS runner_rounds("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, started_at INTEGER NOT NULL,"
            "finished_at INTEGER, stop_reason TEXT, sources_ok INTEGER,"
            "sources_latched INTEGER, items_total INTEGER)")
        conn.commit()
        try:
            while True:
                now = int(self.clock())
                if self._stop_requested():
                    self.stop_reason = "stop_requested"
                    break
                try:
                    self.last_recovery = self.recovery(
                        db_path=self.db, status_path=self.status_path, now=now,
                        stale_after_s=self.stale_after_s)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    # Falha NA recuperação segue a mesma política de erro de
                    # rodada: backoff com teto, nunca loop apertado.
                    self.consecutive_errors += 1
                    self.last_error_class = type(exc).__name__
                    self.report()
                    if self.consecutive_errors >= self.max_consecutive_errors:
                        self.stop_reason = "consecutive_error_cap"
                        self.latched = True
                        break
                    delay = min(
                        self.backoff_base_s * (2 ** (self.consecutive_errors - 1)),
                        self.backoff_max_s)
                    await sleep(delay)
                    continue
                if not self.last_recovery.get("ready"):
                    self.stop_reason = "recovery_not_ready"
                    self.latched = True
                    break
                rowid = self._ledger_start(conn, now)
                runtime = None
                try:
                    runtime = self.runtime_factory(
                        self.db, self.status_path, clock=self.clock,
                        monotonic=self.monotonic,
                        include_batch_two=self.include_batch_two,
                        include_geopolitics=self.include_geopolitics,
                        should_stop=self._stop_requested, rss_kb=self.rss_kb)
                    await runtime.run(client, sleep=sleep,
                                      context_output=context_output)
                    reason = runtime.stop_reason or "completed"
                    self.last_stop_reason = reason
                    self.last_sources = dict(runtime.state)
                    self._ledger_finish(conn, rowid, int(self.clock()), reason,
                                        runtime.state)
                    self.rounds += 1
                    self.consecutive_errors = 0
                    self.last_error_class = None
                    self.report()
                    if reason in TERMINAL_STOP_REASONS:
                        self.stop_reason = reason
                        self.latched = True
                        break
                except asyncio.CancelledError:
                    self._ledger_finish(conn, rowid, int(self.clock()),
                                        "cancelled",
                                        runtime.state if runtime else None)
                    raise
                except Exception as exc:
                    self._ledger_finish(conn, rowid, int(self.clock()),
                                        "error_" + type(exc).__name__,
                                        runtime.state if runtime else None)
                    self.consecutive_errors += 1
                    self.last_error_class = type(exc).__name__
                    self.report()
                    if self.consecutive_errors >= self.max_consecutive_errors:
                        self.stop_reason = "consecutive_error_cap"
                        self.latched = True
                        break
                    delay = min(
                        self.backoff_base_s * (2 ** (self.consecutive_errors - 1)),
                        self.backoff_max_s)
                    await sleep(delay)
                    continue
                if max_rounds is not None and self.rounds >= max_rounds:
                    self.stop_reason = "max_rounds_reached"
                    break
        finally:
            self.active = False
            self.report()
            conn.close()
        return self.report()


# --- CLI de arranque manual -------------------------------------------------
# Arranque SEMPRE manual pelo operador (nunca com o Windows, nunca como
# serviço). httpx só é importado dentro de _amain: importar este módulo não
# abre rede nem exige httpx instalado.


def _parse_args(argv=None):
    import argparse
    parser = argparse.ArgumentParser(
        prog="python -m engine.jobs.rss_continuous",
        description="Coleta RSS contínua das fontes aprovadas. Sem ordens, sem "
                    "modelos. Parada controlada: crie o arquivo-stop.")
    parser.add_argument("--db", required=True, help="caminho do SQLite local")
    parser.add_argument("--status", required=True,
                        help="status JSON no contrato do NewsRuntime")
    parser.add_argument("--report", required=True,
                        help="relatório omnidayt.rss_continuous.v1 (escrita atômica)")
    parser.add_argument("--stop-file", default=None,
                        help="arquivo-stop: quando existir, a coleta encerra com segurança")
    parser.add_argument("--max-rounds", type=int, default=None,
                        help="limite de rodadas (teste/operação manual); padrão: até parada")
    parser.add_argument("--batch-two", action="store_true",
                        help="inclui Agência Brasil (economia/internacional)")
    parser.add_argument("--geopolitics", action="store_true",
                        help="inclui GDELT (geopolítica)")
    return parser.parse_args(argv)


async def _amain(args) -> int:
    import httpx
    runner = ContinuousRssRunner(
        args.db, args.status, args.report, stop_file=args.stop_file,
        include_batch_two=args.batch_two, include_geopolitics=args.geopolitics)
    async with httpx.AsyncClient(timeout=20, follow_redirects=False,
                                 trust_env=False) as client:
        report = await runner.run(client, max_rounds=args.max_rounds)
    resumo = {key: report[key] for key in ("rounds", "stop_reason", "latched")}
    print(json.dumps(resumo, ensure_ascii=False))
    return 2 if report["latched"] else 0


def main(argv=None) -> int:
    return asyncio.run(_amain(_parse_args(argv)))


if __name__ == "__main__":
    raise SystemExit(main())
