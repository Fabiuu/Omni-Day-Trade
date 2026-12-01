"""Bounded paper-cycle runner: reconcile + calibration bundle. No network, no orders."""
import argparse, sqlite3, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.jobs.paper_calibration_cycle import run_paper_calibration
from engine.jobs.paper_cycle import PaperCycle

MAX_RUNTIME_S = 7200
CYCLE_S = 60


def main(db, output):
    conn = sqlite3.connect(db)
    end = time.monotonic() + MAX_RUNTIME_S
    while time.monotonic() < end:
        cycle = PaperCycle(conn)
        outcomes = cycle.on_new_prices()
        payload = run_paper_calibration(conn, output)
        print(f"paper_cycle: {len(outcomes)} resolvidas, "
              f"{payload['considered']} calibradas, digest {payload['digest'][:12]}")
        time.sleep(min(CYCLE_S, max(0, end - time.monotonic())))


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--db', required=True)
    p.add_argument('--output', required=True)
    a = p.parse_args()
    main(a.db, a.output)
