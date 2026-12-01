"""Offline explicit-schema history import, never fetch or guess a DTrader schema."""
import argparse,json,sys
from datetime import datetime
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from engine.data.history_normalization import HistorySchema,normalize_csv,MAX_BYTES


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',type=Path,required=True)
    p.add_argument('--schema',type=Path,required=True)
    p.add_argument('--as-of',required=True)
    p.add_argument('--source-ref',required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args(argv)
    if a.input.is_symlink() or a.schema.is_symlink():raise ValueError('no symlink input')
    if a.input.stat().st_size>MAX_BYTES or a.schema.stat().st_size>8192:raise ValueError('input bound exceeded')
    schema=HistorySchema(**json.loads(a.schema.read_text()))
    result=normalize_csv(a.input.read_bytes(),schema,as_of=datetime.fromisoformat(a.as_of.replace('Z','+00:00')),source_ref=a.source_ref)
    a.output.parent.mkdir(parents=True,exist_ok=True)
    tmp=a.output.with_suffix(a.output.suffix+'.tmp')
    tmp.write_text(json.dumps(result,ensure_ascii=False,indent=2));tmp.replace(a.output)
    return 0


if __name__=='__main__':raise SystemExit(main())
