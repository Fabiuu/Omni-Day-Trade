"""Offline acceptance preparation. Never broker/host acceptance."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

CASES = {
    '2': ('tests/test_forex_acceptance_mocks.py::test_news_blocks_before_agents_and_orders',
          'tests/test_forex_calendar_host_failure.py'),
    '3': ('tests/test_forex_acceptance_mocks.py::test_reconnect_automatic_reauth_boundary',
          'tests/test_forex_acceptance_mocks.py::test_reconnect_terminal_and_stop',
          'tests/test_forex_acceptance_eof.py'),
    '4': ('tests/test_forex_memory_process_restart.py', 'tests/test_forex_host_memory_partition.py',
          'tests/test_forex_context_demo_composition.py::test_composition_explicit_exporter_runs_before_ack_and_reopens'),
}


def run_case(case, root):
    repo = Path(__file__).resolve().parents[1]
    folder = root / ('case-' + case)
    folder.mkdir()
    env = dict(os.environ, ODT_HOME=str(folder / 'home'))
    command = [sys.executable, '-m', 'pytest', '-q', *CASES[case],
               '--junitxml=' + str(folder / 'junit.xml')]
    started = time.monotonic()
    timed_out = False
    with (folder / 'pytest.log').open('w', encoding='utf-8') as log:
        try:
            completed = subprocess.run(command, cwd=repo, env=env, stdout=log,
                                       stderr=subprocess.STDOUT, timeout=180)
            code = completed.returncode
        except subprocess.TimeoutExpired:
            code, timed_out = 124, True
    counts = None
    if (folder / 'junit.xml').exists():
        suites = ET.parse(folder / 'junit.xml').getroot().iter('testsuite')
        counts = {k: 0 for k in ('tests', 'failures', 'errors', 'skipped')}
        for suite in suites:
            for key in counts:
                counts[key] += int(suite.get(key, '0'))
    passed = (code == 0 and counts is not None and counts['tests'] > 0
              and counts['failures'] == counts['errors'] == counts['skipped'] == 0)
    return dict(case=case, status='mock_passed' if passed else 'mock_failed', exit_code=code,
                timed_out=timed_out, counts=counts, elapsed_s=round(time.monotonic()-started, 3),
                log=str(folder/'pytest.log'), junit=str(folder/'junit.xml'))


def main(argv=None):
    parser = argparse.ArgumentParser(description='Offline mock preparation for DEMO acceptance 2/3/4 only')
    parser.add_argument('--case', choices=['2', '3', '4', 'all'], default='all')
    args = parser.parse_args(argv)
    root = Path(tempfile.mkdtemp(prefix='omni-acceptance-mock-'))
    cases = list(CASES) if args.case == 'all' else [args.case]
    results = [run_case(case, root) for case in cases]
    report = dict(mode='offline_mock', broker_acceptance=False, reception_run=False,
                  execution_enabled=False, real_enabled=False, results=results)
    target = root/'report.json'
    target.write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(dict(report=str(target), **report), indent=2))
    return 0 if all(r['status']=='mock_passed' for r in results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
