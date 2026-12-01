# -*- coding: utf-8 -*-
"""Testes adversariais do catálogo de cobertura v3 (as-of por candle epoch).

sqlite em memória; relógios injetados; sem rede. Cobre as objeções do dev A:
deadline como gate (antes de varrer e antes de publicar), conexão exclusiva
obrigatória, semântica as_of por candle epoch (não replay de ingestão),
sem commit alheio (transação do chamador exigida), append-only, tetos de scan.
Sobre 9b4ea8c: budget por round/conta é do B (não tocado aqui).
"""

import sqlite3
from datetime import datetime, timezone

import pytest

from engine.data.coverage_catalog import (
    CatalogError,
    catalog_covers,
    latest_snapshot,
    rebuild_catalog,
    snapshot_as_of,
)
from engine.data.agent_selection_runtime import AgentSelectionRuntime
from tests.test_agent_selection_runtime import (
    CUTOFF,
    NOW,
    T0_EPOCH,
    _FakeMono,
    _mk_conn,
    _proposal,
    _rows,
)


@pytest.fixture(autouse=True)
def _clean_rounds():
    from engine.data import agent_selection_runtime as m
    m._ACTIVE_ROUNDS.clear()
    m._ROUND_BUDGETS.clear()
    yield
    m._ACTIVE_ROUNDS.clear()
    m._ROUND_BUDGETS.clear()


def _rt(conn, **kw):
    args = dict(approved_symbols={"R_100"}, monotonic=_FakeMono(), now_fn=lambda: NOW,
                round_id="rc1", coverage_conn=conn, coverage_conn_exclusive=True)
    args.update(kw)
    return AgentSelectionRuntime(conn, **args)


def _tx_conn(rows):
    """Conexão em autocommit com transação manual aberta (o rebuild exige)."""
    conn = _mk_conn(rows)
    conn.isolation_level = None
    conn.execute("BEGIN")
    return conn


def _snap(conn, symbol, n_from_t0, **kw):
    kw.setdefault("exclusive_conn", True)
    return rebuild_catalog(conn, symbol,
                           as_of_epoch=T0_EPOCH + n_from_t0 * 60,
                           now_epoch=CUTOFF, **kw)


class TestHardPreconditions:
    def test_shared_connection_rejected(self):
        conn = _tx_conn(_rows("R_100", T0_EPOCH, 10))
        with pytest.raises(CatalogError) as ei:
            rebuild_catalog(conn, "R_100", as_of_epoch=T0_EPOCH + 600,
                            now_epoch=CUTOFF)  # sem exclusive_conn
        assert ei.value.reason == "exclusive_connection_required"

    def test_caller_transaction_required(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 10))
        conn.commit()  # sem transação aberta do chamador
        with pytest.raises(CatalogError) as ei:
            _snap(conn, "R_100", 10)
        assert ei.value.reason == "caller_transaction_required"

    def test_deadline_gates_before_scan(self):
        # repro do dev A: 1 barra, monotonic=100, deadline=1 => abort, não ok
        class _Past:
            def __call__(self):
                return 100.0

        conn = _tx_conn(_rows("R_100", T0_EPOCH, 1))
        out = _snap(conn, "R_100", 10, monotonic=_Past(), deadline_mono=1.0)
        assert out["status"] == "aborted"
        assert out["abort_reason"] == "deadline"
        assert out["rows_scanned"] == 0  # nada varrido
        assert latest_snapshot(conn, "R_100", CUTOFF) is None  # nada publicado

    def test_deadline_gates_before_publish(self):
        # deadline estoura DEPOIS do scan mas ANTES do INSERT: nada publicado
        class _Flip:
            def __init__(self):
                self.calls = 0

            def __call__(self):
                self.calls += 1
                return 0.5 if self.calls <= 1 else 100.0  # só o pré-scan passa

        conn = _tx_conn(_rows("R_100", T0_EPOCH, 3))  # < 4096: sem check no meio
        out = _snap(conn, "R_100", 10, monotonic=_Flip(), deadline_mono=1.0)
        assert out["status"] == "aborted"
        assert out["abort_reason"] == "deadline"
        assert latest_snapshot(conn, "R_100", CUTOFF) is None


class TestAsOfSemantics:
    def test_records_only_data_before_as_of(self):
        conn = _tx_conn(_rows("R_100", T0_EPOCH, 100))
        out = _snap(conn, "R_100", 10)
        assert out["status"] == "ok"
        assert out["bar_count"] == 10
        assert out["last_epoch"] == T0_EPOCH + 9 * 60

    def test_append_only_history_and_replay(self):
        conn = _tx_conn(_rows("R_100", T0_EPOCH, 100))
        _snap(conn, "R_100", 10)
        _snap(conn, "R_100", 50)
        s10 = snapshot_as_of(conn, "R_100", T0_EPOCH + 10 * 60)
        s50 = snapshot_as_of(conn, "R_100", T0_EPOCH + 50 * 60)
        assert s10["bar_count"] == 10 and s50["bar_count"] == 50
        assert s10["catalog_version"] == 1 and s50["catalog_version"] == 2
        got = latest_snapshot(conn, "R_100", T0_EPOCH + 30 * 60)
        assert got["as_of_epoch"] == T0_EPOCH + 10 * 60

    def test_same_as_of_never_overwrites(self):
        conn = _tx_conn(_rows("R_100", T0_EPOCH, 100))
        _snap(conn, "R_100", 10)
        out = _snap(conn, "R_100", 10)
        assert out["status"] == "conflict"
        assert out["abort_reason"] == "as_of_already_exists"
        s = snapshot_as_of(conn, "R_100", T0_EPOCH + 10 * 60)
        assert s["catalog_version"] == 1

    def test_late_backfill_joins_later_rebuild_honestly(self):
        # documenta a semântica (3): backfill com epoch antigo ENTRA num
        # rebuild posterior - as_of é por candle epoch, NÃO replay de ingestão
        conn = _tx_conn(_rows("R_100", T0_EPOCH, 10))
        _snap(conn, "R_100", 10)
        conn.executemany("INSERT INTO candles VALUES (?,?,?,?,?,?,?)",
                         _rows("R_100", T0_EPOCH + 10 * 60, 5))
        out = rebuild_catalog(conn, "R_100", as_of_epoch=T0_EPOCH + 10 * 60,
                              now_epoch=CUTOFF, exclusive_conn=True)
        assert out["status"] == "conflict"  # mesmo as_of: não reescreve
        out2 = _snap(conn, "R_100", 15)
        assert out2["bar_count"] == 15  # backfill incluído no novo as_of

    def test_gap_count_streaming(self):
        rows = _rows("R_100", T0_EPOCH, 50) + _rows("R_100", T0_EPOCH + 60 * 60, 10)
        conn = _tx_conn(rows)
        out = _snap(conn, "R_100", 200)
        assert out["gap_count"] == 1

    def test_row_ceiling_aborts_without_writing(self):
        conn = _tx_conn(_rows("R_100", T0_EPOCH, 100))
        out = _snap(conn, "R_100", 200, max_rows=10)
        assert out["status"] == "aborted"
        assert out["abort_reason"] == "scan_row_limit"
        assert latest_snapshot(conn, "R_100", CUTOFF) is None

    def test_opcode_abort_preserves_previous(self):
        conn = _tx_conn(_rows("R_100", T0_EPOCH, 20000))
        _snap(conn, "R_100", 10)
        out = _snap(conn, "R_100", 20000, max_opcode_ticks=1)
        assert out["status"] == "aborted"
        s = snapshot_as_of(conn, "R_100", T0_EPOCH + 10 * 60)
        assert s is not None and s["bar_count"] == 10


class TestSavepointBehavior:
    def test_stays_inside_caller_transaction(self):
        conn = _tx_conn(_rows("R_100", T0_EPOCH, 100))
        out = _snap(conn, "R_100", 10)
        assert out["status"] == "ok"
        assert conn.in_transaction is True  # rebuild NÃO comitou
        conn.execute("ROLLBACK")
        with pytest.raises(sqlite3.OperationalError):
            latest_snapshot(conn, "R_100", CUTOFF)  # tabela caiu junto

    def test_sql_conflict_releases_savepoint_and_caller_tx_survives(self):
        conn = _tx_conn(_rows("R_100", T0_EPOCH, 100))
        _snap(conn, "R_100", 10)
        out = _snap(conn, "R_100", 10)  # conflito de PK
        assert out["status"] == "conflict"
        assert conn.in_transaction is True  # tx do chamador íntegra
        assert conn.execute("SELECT COUNT(*) FROM coverage_catalog").fetchone()[0] == 1
        # erro Python posterior não deixa savepoint pendurado
        out2 = _snap(conn, "R_100", 20)
        assert out2["status"] == "ok"


class TestNoFutureLeak:
    def test_dev_a_repro_cutoff_before_as_of(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        conn.isolation_level = None
        conn.execute("BEGIN")
        _snap(conn, "R_100", 100)
        conn.execute("COMMIT")
        rt = _rt(conn)
        cutoff10 = T0_EPOCH + 10 * 60
        m = rt.discover_manifest("R_100", cutoff_epoch=cutoff10)["manifest"]
        assert m["source"] == "local_sqlite:candles"  # sem as_of <= cutoff10
        assert m["bars"] == 10                        # NUNCA 100
        assert m["end_epoch"] == cutoff10
        assert m["status"] == "ok"
        rt.close()

    def test_as_of_within_cutoff_serves_point_in_time(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        conn.isolation_level = None
        conn.execute("BEGIN")
        _snap(conn, "R_100", 10)
        _snap(conn, "R_100", 100)
        conn.execute("COMMIT")
        rt = _rt(conn)
        m = rt.discover_manifest("R_100", cutoff_epoch=T0_EPOCH + 10 * 60)["manifest"]
        assert m["source"] == "coverage_catalog"
        assert m["bars"] == 10
        assert m["as_of_epoch"] == T0_EPOCH + 10 * 60
        rt.close()

    def test_empty_as_of_is_not_proof_of_absence(self):
        conn = _tx_conn([])
        _snap(conn, "R_100", 10)
        row = latest_snapshot(conn, "R_100", T0_EPOCH + 10 * 60)
        assert row["last_epoch"] is None
        assert catalog_covers(row, T0_EPOCH + 10 * 60) is False


class TestRuntimeIntegration:
    def _conn_with_catalog(self, n=100):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, n))
        conn.isolation_level = None
        conn.execute("BEGIN")
        _snap(conn, "R_100", n)
        conn.execute("COMMIT")
        return conn

    def test_catalog_hit_zero_scan(self):
        conn = self._conn_with_catalog()
        rt = _rt(conn)
        m = rt.discover_manifest("R_100", cutoff_epoch=T0_EPOCH + 100 * 60)["manifest"]
        assert m["source"] == "coverage_catalog"
        assert m["opcode_ticks"] == 0
        assert m["bars"] == 100
        assert m["content_digest"] is None
        rt.close()

    def test_stale_as_of_falls_back(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        conn.isolation_level = None
        conn.execute("BEGIN")
        _snap(conn, "R_100", 10)
        conn.execute("COMMIT")
        rt = _rt(conn)
        m = rt.discover_manifest("R_100", cutoff_epoch=T0_EPOCH + 100 * 60)["manifest"]
        assert m["source"] == "local_sqlite:candles"
        assert m["bars"] == 100
        rt.close()

    def test_missing_table_falls_back(self):
        conn = _mk_conn(_rows("R_100", T0_EPOCH, 100))
        rt = _rt(conn)
        m = rt.discover_manifest("R_100", cutoff_epoch=CUTOFF)["manifest"]
        assert m["source"] == "local_sqlite:candles"
        assert m["bars"] == 100
        rt.close()

    def test_serve_receipt_uses_catalog_ref(self):
        conn = self._conn_with_catalog()
        rt = _rt(conn)
        sel = rt.validate_proposal(_proposal(), proposed_by="a")
        _, rec, _ = rt.serve(sel, proposed_by="a", round_id="rc1", cutoff_epoch=CUTOFF)
        d = rec.to_dict()
        assert d["coverage_status"] == "ok"
        assert len(d["manifest_refs"]) == 1
        assert rec.bar_count == 10
        assert rec.partial is False
        rt.close()

    def test_catalog_covers_boundary_rule(self):
        conn = self._conn_with_catalog()
        row = latest_snapshot(conn, "R_100", CUTOFF)
        last = row["last_epoch"]
        assert catalog_covers(row, last + 60) is True
        assert catalog_covers(row, last + 120) is False
