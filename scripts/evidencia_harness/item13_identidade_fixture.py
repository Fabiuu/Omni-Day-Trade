# Synthetic Windows preflight only. No latency probe or trading imports.
import argparse
import contextlib
import csv
import io
import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import sonda_item13_v1 as aggregator


def stage(series):
    series.mkdir()
    for index in range(aggregator.EPISODIOS):
        base = series / f'episodio-{index:02}'
        base.with_suffix('.xml').write_text('<testsuite><testcase name="fixture"/></testsuite>', encoding='utf-8')
        base.with_suffix('.json').write_text(json.dumps({
            'versao': aggregator.VERSAO,
            'maquina': {
                'machine_id_kind': 'indisponivel', 'machine_id_sha256': None,
                'hostname_sha256': None, 'os_family': 'windows', 'kernel_release': 'fixture',
            },
            'envios': [
                {'episodio': index, 'aquecimento': warmup, 'simbolo': f'simulado-{symbol}',
                 'decisao_ns': 0, 'escrita_ns': 10,
                 'esperas': [{'ident': 'synthetic', 'fase': 'A0', 'inicio_ns': 1, 'fim_ns': 2}]}
                for warmup in (False, True) for symbol in range(aggregator.ENVIOS_POR_EPISODIO)
            ],
        }), encoding='utf-8')


def tcp(address, port):
    try:
        with socket.create_connection((address, port), timeout=3):
            return 'allowed'
    except OSError as exc:
        if exc.winerror == 10013:
            return 'denied'
        # Timeout, refused, missing route, etc. do not prove policy denial.
        return 'inconclusive'


def check_denied(path, action):
    try:
        action()
    except PermissionError as exc:
        if exc.winerror in (5, 13) and Path(exc.filename or '').name == path.name:
            return True
        raise
    return False


def probe(args):
    whoami = Path(os.environ['SystemRoot']) / 'System32' / 'whoami.exe'
    ident = subprocess.run([whoami, '/user', '/fo', 'csv', '/nh'],
                           check=True, capture_output=True, text=True, timeout=5)
    matches_sid = next(csv.reader(io.StringIO(ident.stdout.strip())))[1] == args.sid
    if not matches_sid:
        print('ITEM13_IDENTITY_MISMATCH', file=sys.stderr)
        raise SystemExit(23)
    output = {'matches_sid': matches_sid, 'tcp': tcp(args.ip, args.port)}
    if args.fixture is not None:
        env_keys = {'SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP', 'PATH', '__COMPAT_LAYER', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA', 'PSMODULEPATH'}
        source = args.fixture / 'marker.txt'
        outside = args.outside / 'marker.txt'
        output.update(
            env_allowlist=set(os.environ) <= env_keys,
            fixture_read=source.read_text(encoding='utf-8') == 'fixture sintetica',
            outside_read_denied=check_denied(outside, lambda: outside.read_bytes()),
            fixture_write_denied=check_denied(source, lambda: source.open('ab').close()),
        )
        with contextlib.redirect_stdout(io.StringIO()) as summary:
            status = aggregator.main([str(args.fixture / 'series')])
        counts = json.loads(summary.getvalue())
        output['aggregator_inside_ok'] = status == 0 and counts['amostras'] == 30
        forbidden_series = args.outside / 'series'
        with contextlib.redirect_stdout(io.StringIO()):
            output['aggregator_outside_denied'] = check_denied(
                forbidden_series / 'episodio-00.xml', lambda: aggregator.main([str(forbidden_series)]),
            )
        args.output.write_text('ok', encoding='utf-8')
        output['output_writable'] = True
    print(json.dumps(output))


def main():
    parser = argparse.ArgumentParser()
    roles = parser.add_subparsers(dest='role', required=True)
    generator = roles.add_parser('stage')
    generator.add_argument('series', type=Path)
    worker = roles.add_parser('probe')
    worker.add_argument('sid')
    worker.add_argument('ip')
    worker.add_argument('port', type=int)
    worker.add_argument('--fixture', type=Path)
    worker.add_argument('--outside', type=Path)
    worker.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.role == 'stage':
        stage(args.series)
    else:
        if (args.fixture is not None) != (args.outside is not None) or (
                args.fixture is not None) != (args.output is not None):
            parser.error('fixture, outside and output must be provided together')
        probe(args)


if __name__ == '__main__':
    main()
