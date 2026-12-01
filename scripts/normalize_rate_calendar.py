"""Normalize a saved official source; no HTTP requests or engine activation."""
from __future__ import annotations
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from engine.data.rate_calendars import parse_fed,parse_copom,parse_ecb,MAX_BYTES


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',choices=('fed','bcb','ecb'),required=True)
    parser.add_argument('--input',type=Path,required=True)
    parser.add_argument('--fetched-ts',type=int,required=True,
                        help='Actual source fetch timestamp, not normalization time')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args(argv)
    if args.input.stat().st_size>MAX_BYTES: raise ValueError('source exceeds limit')
    fn={'fed':parse_fed,'bcb':parse_copom,'ecb':parse_ecb}[args.source]
    rows=fn(args.input.read_text(encoding='utf-8-sig'),fetched_ts=args.fetched_ts)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    tmp=args.output.with_suffix(args.output.suffix+'.tmp')
    tmp.write_text(json.dumps({'schema_version':1,'research_only':True,
                              'events':[asdict(r) for r in rows]},indent=2))
    tmp.replace(args.output)
    return 0


if __name__=='__main__': raise SystemExit(main())
