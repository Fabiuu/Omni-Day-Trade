"""Read local readiness as JSON. No network or model execution."""
import argparse,json,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from engine.jobs.ecosystem_health import ecosystem_health
if __name__=='__main__':
    p=argparse.ArgumentParser()
    for name in ('news_path','context_path','macro_path'):p.add_argument('--'+name.replace('_','-'))
    p.add_argument('--symbol',default='R_100');a=vars(p.parse_args());print(json.dumps(ecosystem_health(**a,now=int(time.time())),indent=2))
