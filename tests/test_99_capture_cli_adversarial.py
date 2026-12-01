#!/usr/bin/env python3
"""Adversarial tests for scripts/validate_capture.py CLI and _atomic_write."""

from __future__ import annotations

import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "validate_capture.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("validate_capture", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _valid_csv_row() -> str:
    # header + 1 row: R_100,60,1767225540,1,2,.5,1.5
    return "symbol,granularity_s,epoch,open,high,low,close\nR_100,60,1767225540,1,2,.5,1.5\n"


def _aware_as_of() -> datetime:
    return datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)


class TestAtomicWrite:
    """Direct tests of _atomic_write function."""

    def test_symlink_destination_rejected(self, tmp_path: Path):
        mod = _load_module()
        target = tmp_path / "report.txt"
        target.write_text("original")
        link = tmp_path / "link.txt"
        link.symlink_to(target)
        with pytest.raises(ValueError, match="Destino de relatório não pode usar symlink"):
            mod._atomic_write(link, "new content")
        # Target unchanged
        assert target.read_text() == "original"

    def test_symlink_parent_rejected(self, tmp_path: Path):
        mod = _load_module()
        real_dir = tmp_path / "real"
        real_dir.mkdir()
        link_dir = tmp_path / "linkdir"
        link_dir.symlink_to(real_dir)
        dest = link_dir / "report.txt"
        with pytest.raises(ValueError, match="Destino de relatório não pode usar symlink"):
            mod._atomic_write(dest, "content")

    def test_replace_failure_preserves_existing_and_cleans_temp(self, tmp_path: Path):
        mod = _load_module()
        dest = tmp_path / "report.txt"
        dest.write_text("original content")

        def failing_replace(src, dst):
            raise OSError("disk full")

        with patch("os.replace", side_effect=failing_replace):
            with pytest.raises(OSError, match="disk full"):
                mod._atomic_write(dest, "new content")

        # Original preserved
        assert dest.read_text() == "original content"
        # No temp file left behind
        temps = list(tmp_path.glob(".capture-*.tmp"))
        assert not temps

    def test_success_overwrites_exactly_no_temp_remains(self, tmp_path: Path):
        mod = _load_module()
        dest = tmp_path / "report.txt"
        dest.write_text("old")
        mod._atomic_write(dest, "new content")
        assert dest.read_text() == "new content"
        temps = list(tmp_path.glob(".capture-*.tmp"))
        assert not temps

    def test_existing_fixedname_tmp_symlink_not_followed_or_overwritten(self, tmp_path: Path):
        mod = _load_module()
        # Create a symlink with the exact temp prefix pattern that could be generated
        dest = tmp_path / "report.txt"
        dest.write_text("original")
        # The temp file uses prefix ".capture-" and suffix ".tmp"
        # Create a symlink with a plausible name
        victim = tmp_path / "victim.txt"
        victim.write_text("must remain unchanged")
        temp_like = tmp_path / ".report.txt.tmp"
        temp_like.symlink_to(victim)
        mod._atomic_write(dest, "new content")
        assert dest.read_text() == "new content"
        # The symlink should still exist and not have been overwritten
        assert temp_like.is_symlink()
        assert temp_like.readlink() == victim
        assert victim.read_text() == "must remain unchanged"


class TestCLIAdversarial:
    """CLI tests using the module's main() via importlib."""

    def _run_cli(self, mod, args: list[str]) -> int:
        return mod.main(args)

    def test_output_path_equals_input_source_rejects(self, tmp_path: Path):
        mod = _load_module()
        # Input file named report.json with valid CSV content
        inp = tmp_path / "report.json"
        inp.write_text(_valid_csv_row())
        out_dir = tmp_path
        with pytest.raises(SystemExit) as exc:
            self._run_cli(mod, [
                "--input", str(inp),
                "--format", "csv",
                "--as-of", "2026-01-01T00:00:00+00:00",
                "--source-kind", "public_capture",
                "--out-dir", str(out_dir),
                "--mode", "binary",
            ])
        assert exc.value.code != 0
        # Source unchanged
        assert inp.read_text() == _valid_csv_row()
        # Out dir not created (or empty)
        assert sorted(p.name for p in out_dir.iterdir()) == ["report.json"]

    def test_provenance_output_collision_rejects(self, tmp_path: Path):
        mod = _load_module()
        inp = tmp_path / "data.csv"
        inp.write_text(_valid_csv_row())
        out_dir = tmp_path / "out"
        out_dir.mkdir()
        prov = out_dir / "report.json"
        prov.write_text(json.dumps({
            "source": "wss://ws.derivws.com/websockets/v3",
            "method": "ticks_history",
            "requested_symbol": "R_100",
            "requested_granularity_s": 60,
            "received_count": 1,
            "received_first_epoch": 1767225540,
            "received_last_epoch": 1767225540,
            "collection_utc_ms": 1767225540000,
            "guard_status": "ok",
            "read_only": True,
        }))
        before = prov.read_bytes()
        with pytest.raises(SystemExit) as exc:
            self._run_cli(mod, [
                "--input", str(inp),
                "--format", "csv",
                "--as-of", "2026-01-01T00:00:00+00:00",
                "--source-kind", "public_capture",
                "--provenance", str(prov),
                "--out-dir", str(out_dir),
                "--mode", "binary",
            ])
        assert exc.value.code != 0
        assert prov.read_bytes() == before
        assert inp.read_text() == _valid_csv_row()

    def test_as_of_naive_fails(self, tmp_path: Path):
        mod = _load_module()
        inp = tmp_path / "data.csv"
        inp.write_text(_valid_csv_row())
        out_dir = tmp_path / "out"
        with pytest.raises(SystemExit) as exc:
            self._run_cli(mod, [
                "--input", str(inp),
                "--format", "csv",
                "--as-of", "2026-01-01T00:00:00",  # naive, no timezone
                "--source-kind", "public_capture",
                "--out-dir", str(out_dir),
                "--mode", "binary",
            ])
        assert exc.value.code != 0

    def test_crypto_mode_fails_before_loading(self, tmp_path: Path):
        mod = _load_module()
        inp = tmp_path / "data.csv"
        inp.write_text(_valid_csv_row())
        out_dir = tmp_path / "out"
        with pytest.raises(SystemExit) as exc:
            self._run_cli(mod, [
                "--input", str(inp),
                "--format", "csv",
                "--as-of", "2026-01-01T00:00:00+00:00",
                "--source-kind", "public_capture",
                "--out-dir", str(out_dir),
                "--mode", "crypto",
            ])
        assert exc.value.code != 0

    def test_missing_input_fails_without_creating_outdir(self, tmp_path: Path):
        mod = _load_module()
        inp = tmp_path / "nonexistent.csv"
        out_dir = tmp_path / "out"
        with pytest.raises(SystemExit) as exc:
            self._run_cli(mod, [
                "--input", str(inp),
                "--format", "csv",
                "--as-of", "2026-01-01T00:00:00+00:00",
                "--source-kind", "public_capture",
                "--out-dir", str(out_dir),
                "--mode", "binary",
            ])
        assert exc.value.code != 0
        assert not out_dir.exists()

    def test_outdir_symlink_rejected(self, tmp_path: Path):
        mod = _load_module()
        inp = tmp_path / "data.csv"
        inp.write_text(_valid_csv_row())
        real_out = tmp_path / "real_out"
        real_out.mkdir()
        link_out = tmp_path / "link_out"
        link_out.symlink_to(real_out)
        with pytest.raises(SystemExit) as exc:
            self._run_cli(mod, [
                "--input", str(inp),
                "--format", "csv",
                "--as-of", "2026-01-01T00:00:00+00:00",
                "--source-kind", "public_capture",
                "--out-dir", str(link_out),
                "--mode", "binary",
            ])
        assert exc.value.code != 0
