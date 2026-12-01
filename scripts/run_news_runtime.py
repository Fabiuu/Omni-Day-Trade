"""Opt-in two-hour RSS service checkpoint, separate from the synthetic engine."""
import argparse,asyncio,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from engine.jobs.news_runtime import NewsRuntime
async def main(db,status,batch_two=False,geopolitics=False,context_output=None):
    import httpx
    r=NewsRuntime(db,status,include_batch_two=batch_two,include_geopolitics=geopolitics)
    async with httpx.AsyncClient(timeout=httpx.Timeout(20),follow_redirects=False,trust_env=False) as c:
        await r.run(c,context_output=context_output)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--execute-approved-sources',action='store_true');p.add_argument('--db',required=True);p.add_argument('--status',required=True);p.add_argument('--include-reviewed-batch-two',action='store_true');p.add_argument('--include-geopolitics',action='store_true');p.add_argument('--context-output');a=p.parse_args()
    if not a.execute_approved_sources:p.error('explicit approved sources flag required')
    asyncio.run(main(a.db,a.status,a.include_reviewed_batch_two,a.include_geopolitics,a.context_output))
