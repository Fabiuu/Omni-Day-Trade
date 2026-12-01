#!/usr/bin/env python3
"""Valida offline uma captura de candles; nunca coleta nem altera a fonte."""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _aware_timestamp(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("--as-of deve ser timestamp ISO-8601 válido") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise argparse.ArgumentTypeError("--as-of deve incluir fuso horário")
    return parsed


def _atomic_write(path: Path, content: str) -> None:
    if path.is_symlink() or any(p.is_symlink() for p in path.parent.parents) or path.parent.is_symlink():
        raise ValueError("Destino de relatório não pode usar symlink")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=".capture-", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Avalia captura de candles offline")
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--format", required=True, choices=("csv", "sqlite"))
    parser.add_argument("--as-of", required=True, type=_aware_timestamp)
    parser.add_argument("--source-kind", required=True, choices=("synthetic", "public_capture"))
    parser.add_argument("--provenance", type=Path)
    parser.add_argument("--out-dir", required=True, type=Path)
    parser.add_argument("--mode", default="binary", choices=("binary",))
    args = parser.parse_args(argv)
    if not args.input.is_file():
        parser.error("--input deve apontar para arquivo existente")

    try:
        from engine.data.candle_import import load_candle_csv, load_candle_sqlite
    except ImportError as exc:
        parser.error(f"importador T96 indisponível: {exc}")
    from engine.backtest.capture_confidence import format_pipeline_report, run_confidence_pipeline

    loader = load_candle_csv if args.format == "csv" else load_candle_sqlite
    if any((args.out_dir / name).resolve() == args.input.resolve() for name in ("report.json", "report.txt")):
        parser.error("Relatório não pode substituir a fonte")
    if args.provenance and any((args.out_dir / name).resolve() == args.provenance.resolve() for name in ("report.json", "report.txt")):
        parser.error("Relatório não pode substituir a proveniência")
    dataset = loader(args.input, as_of=args.as_of, source_kind=args.source_kind, mode=args.mode,
                     provenance_path=args.provenance)
    if any(p.is_symlink() for p in (args.out_dir, *args.out_dir.parents)):
        parser.error("Diretório de relatório não pode usar symlink")
    report = run_confidence_pipeline(dataset)
    rendered = format_pipeline_report(report)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    _atomic_write(args.out_dir / "report.json", json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    _atomic_write(args.out_dir / "report.txt", rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
