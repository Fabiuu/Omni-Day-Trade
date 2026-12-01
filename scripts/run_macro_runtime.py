import sys,asyncio,argparse
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from engine.jobs.macro_runtime import run
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--execute-reviewed-bcb',action='store_true');p.add_argument('--db',required=True);p.add_argument('--output',required=True);a=p.parse_args()
    if not a.execute_reviewed_bcb:p.error('explicit reviewed BCB opt-in required')
    asyncio.run(run(a.db,a.output))
