"""Bounded independent local consumer; no network/provider requests."""
import argparse,asyncio,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from engine.jobs.source_context_cycle import consume_source_context
async def main(db,output):
    end=time.monotonic()+7200
    while time.monotonic()<end:
        await consume_source_context(db,output)
        await asyncio.sleep(min(900,max(0,end-time.monotonic())))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--db',required=True);p.add_argument('--output',required=True);a=p.parse_args()
    asyncio.run(main(a.db,a.output))
