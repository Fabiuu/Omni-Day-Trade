#!/usr/bin/env python3
"""Coletor público somente-leitura de candles da Deriv (manual, sem auto-start).

Uso:
  python scripts/capture_deriv_public.py [--symbol R_100] [--granularity 60] [--count 1000]
                                        [--data-root data/readonly_deriv] [--timeout 60]

Símbolos permitidos: R_100, R_75, R_50.
Granularidade: múltiplo de 60 (ex.: 60, 300, 900).
Count: 1 a 5000 por execução por símbolo.

Não lê variáveis de ambiente (sem DERIV_API_TOKEN).
Não faz authorize, portfolio, buy — apenas ping + ticks_history.
Timeout global ≤ 60s, uma conexão, sem retry.
Guarda recursos: 500MiB RAM / 50% CPU sustentada 10s (poll 1s).
Salva SQLite + provenance JSON em data/readonly_deriv/ (sem traversal/symlink).
Validação estrita: finitos/sem NaN, OHLC, epoch UTC≥0 múltiplo de 60, únicos ordenados.
Atômico: transação + batch insert após validação total.

ESTE SCRIPT NÃO INSTALA NADA NO PC, NÃO FAZ AUTO-START, NÃO VARRE REDE/ARQUIVOS.
Medição Windows real pendente — use por sua conta e risco.
Coleta SOMENTE se você lançar manualmente no futuro.
Sem ordem/upload automático.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Works from a source checkout and a portable folder, including paths with spaces.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.relay.public_capture import (
    run_public_capture,
    PublicCaptureError,
    ValidationError,
    PathError,
    NetworkError,
    ALLOWED_SYMBOLS,
    MAX_COUNT_PER_SYMBOL,
    GLOBAL_TIMEOUT_S,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Coletor público somente-leitura de candles da Deriv",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "--symbol",
        default="R_100",
        choices=sorted(ALLOWED_SYMBOLS),
        help=f"Símbolo (padrão: R_100). Permitidos: {', '.join(sorted(ALLOWED_SYMBOLS))}",
    )
    parser.add_argument(
        "--granularity",
        type=int,
        default=60,
        help="Granularidade em segundos, múltiplo de 60 (padrão: 60)",
    )
    parser.add_argument(
        "--count",
        type=int,
        default=1000,
        help=f"Quantidade de candles (1 a {MAX_COUNT_PER_SYMBOL}, padrão: 1000)",
    )
    parser.add_argument(
        "--data-root",
        default="data/readonly_deriv",
        help="Pasta raiz dos dados (padrão: data/readonly_deriv, restrito a subpasta)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=GLOBAL_TIMEOUT_S,
        help=f"Timeout global em segundos (padrão: {GLOBAL_TIMEOUT_S})",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    # Validações antecipadas (mensagens claras em pt-BR)
    if args.granularity <= 0 or args.granularity % 60 != 0:
        print(f"ERRO: Granularidade deve ser múltiplo de 60 e > 0, recebido: {args.granularity}", file=sys.stderr)
        return 1
    if args.count <= 0 or args.count > MAX_COUNT_PER_SYMBOL:
        print(f"ERRO: Count deve ser 1..{MAX_COUNT_PER_SYMBOL}, recebido: {args.count}", file=sys.stderr)
        return 1
    if not __import__("math").isfinite(args.timeout) or args.timeout <= 0 or args.timeout > GLOBAL_TIMEOUT_S:
        print(f"ERRO: Timeout deve ser > 0 e ≤ {GLOBAL_TIMEOUT_S}s, recebido: {args.timeout}", file=sys.stderr)
        return 1

    print(f"Iniciando captura pública: symbol={args.symbol} granularity={args.granularity}s count={args.count}")
    print(f"Data root: {args.data_root}")
    print(f"Timeout: {args.timeout}s")
    print("Aviso: medição Windows real pendente. Use por conta e risco.")

    try:
        candles, provenance = run_public_capture(
            symbol=args.symbol,
            granularity_s=args.granularity,
            count=args.count,
            data_root=args.data_root,
            timeout_s=args.timeout,
        )
        print(f"OK: {len(candles)} candles salvos.")
        print(f"Range: epoch {provenance.received_first_epoch} a {provenance.received_last_epoch}")
        print(f"Proveniência: {provenance.collection_utc_ms} UTC, guard_status={provenance.guard_status}")
        return 0
    except ValidationError as exc:
        print(f"ERRO de validação: {exc}", file=sys.stderr)
        return 2
    except PathError as exc:
        print(f"ERRO de caminho: {exc}", file=sys.stderr)
        return 3
    except NetworkError as exc:
        print(f"ERRO de rede (uma tentativa, sem retry): {exc}", file=sys.stderr)
        return 4
    except PublicCaptureError as exc:
        print(f"ERRO de captura: {exc}", file=sys.stderr)
        return 5
    except KeyboardInterrupt:
        print("\nInterrompido pelo usuário.", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"ERRO inesperado: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
