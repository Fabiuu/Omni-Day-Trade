#!/usr/bin/env python3
"""Monitor offline do aceite 5 (DEMO): RAM/CPU do processo, validade/renovacao
do token Deriv (so logica, sem token real), heartbeat e log por minuto.
Sem rede. Coleta via backend /proc (Linux) ou ctypes (Windows), selecionado
por --collector (padrao auto por plataforma)."""

import argparse
import json
import os
import sys
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from engine.application.forex_demo_monitor_collectors import select_collector


def classify_token(*, now_ms, expires_at_ms, renew_before_ms=600000):
    if type(now_ms) is not int or type(expires_at_ms) is not int \
            or type(renew_before_ms) is not int:
        raise ValueError('invalid_token_times')
    if now_ms < 0 or expires_at_ms <= 0 or renew_before_ms <= 0:
        raise ValueError('invalid_token_times')
    if now_ms >= expires_at_ms:
        return 'expired'
    if expires_at_ms - now_ms <= renew_before_ms:
        return 'renew_due'
    return 'valid'


def next_renewal_at_ms(*, expires_at_ms, renew_before_ms=600000):
    if type(expires_at_ms) is not int or type(renew_before_ms) is not int:
        raise ValueError('invalid_token_times')
    if expires_at_ms <= 0 or renew_before_ms <= 0:
        raise ValueError('invalid_token_times')
    return expires_at_ms - renew_before_ms


def ram_aviso_pct_padrao():
    """Aviso de RAM do sistema (decisão registrada): 92%, mesma config do
    aviso do guard do harness (env ODT_RAM_AVISO_PCT). Invalido = 92."""
    try:
        v = float(os.environ.get('ODT_RAM_AVISO_PCT') or 92.0)
    except ValueError:
        return 92.0
    return v if 0.0 < v <= 100.0 else 92.0


def evaluate_alerts(*, machine_ram_pct, machine_ram_alert_pct=None,
                    process_rss_mb, process_rss_alert_mb=512.0,
                    process_cpu, process_cpu_alert_pct=90.0,
                    token_status):
    if machine_ram_alert_pct is None:
        machine_ram_alert_pct = ram_aviso_pct_padrao()
    for val in (machine_ram_pct, machine_ram_alert_pct, process_rss_mb,
                process_rss_alert_mb, process_cpu, process_cpu_alert_pct):
        if type(val) is not int and type(val) is not float:
            raise ValueError('invalid_alert_inputs')
    if type(token_status) is not str:
        raise ValueError('invalid_alert_inputs')
    alerts = []
    if machine_ram_pct > machine_ram_alert_pct:
        alerts.append('machine_ram_high')
    if process_rss_mb > process_rss_alert_mb:
        alerts.append('process_rss_high')
    if process_cpu > process_cpu_alert_pct:
        alerts.append('process_cpu_high')
    if token_status == 'expired':
        alerts.append('token_expired')
    elif token_status == 'renew_due':
        alerts.append('token_renew_due')
    return sorted(alerts)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Monitor offline do aceite 5 (DEMO)')
    parser.add_argument('--pid', type=int, default=os.getpid())
    parser.add_argument('--token-expires-at-ms', type=int, default=None)
    parser.add_argument('--renew-before-ms', type=int, default=600000)
    parser.add_argument('--machine-ram-alert-pct', type=float,
                        default=ram_aviso_pct_padrao())
    parser.add_argument('--process-rss-alert-mb', type=float, default=512.0)
    parser.add_argument('--process-cpu-alert-pct', type=float, default=90.0)
    parser.add_argument('--interval-seconds', type=float, default=60.0)
    parser.add_argument('--log-file', type=str, default=None)
    parser.add_argument('--collector', type=str, default='auto',
                        choices=('auto', 'proc', 'windows'))
    parser.add_argument('--once', action='store_true')
    parser.add_argument('--max-beats', type=int, default=None)
    args = parser.parse_args(argv)

    if args.interval_seconds <= 0:
        print('interval-seconds must be > 0', file=sys.stderr)
        return 1

    try:
        collector = select_collector(args.collector)
    except ValueError as e:
        print('collector unavailable: %s' % e, file=sys.stderr)
        return 2

    beat = 0
    try:
        while True:
            beat += 1
            ts_iso = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
            now_ms = int(time.time() * 1000)

            try:
                machine_mem_pct_val = collector.machine_mem_pct()
            except Exception:
                machine_mem_pct_val = 0.0

            process_state = 'ok'
            process_rss_mb = None
            process_cpu_pct_val = None
            try:
                sample = collector.process_sample(args.pid)
                process_rss_mb = sample['rss_mb']
                process_cpu_pct_val = sample['cpu_pct']
            except FileNotFoundError:
                process_state = 'gone'
            except Exception:
                process_state = 'gone'

            if args.token_expires_at_ms is not None:
                token_status = classify_token(
                    now_ms=now_ms,
                    expires_at_ms=args.token_expires_at_ms,
                    renew_before_ms=args.renew_before_ms)
            else:
                token_status = 'not_configured'

            alerts = evaluate_alerts(
                machine_ram_pct=machine_mem_pct_val,
                machine_ram_alert_pct=args.machine_ram_alert_pct,
                process_rss_mb=process_rss_mb
                if process_rss_mb is not None else 0.0,
                process_rss_alert_mb=args.process_rss_alert_mb,
                process_cpu=process_cpu_pct_val
                if process_cpu_pct_val is not None else 0.0,
                process_cpu_alert_pct=args.process_cpu_alert_pct,
                token_status=token_status)
            if process_state == 'gone':
                alerts.append('process_gone')
                alerts = sorted(set(alerts))

            heartbeat = {
                'action': 'none',
                'alerts': alerts,
                'beat': beat,
                'environment': 'demo',
                'machine_mem_pct': round(machine_mem_pct_val, 1),
                'pid': args.pid,
                'process_cpu_pct': process_cpu_pct_val,
                'process_rss_mb': process_rss_mb,
                'process_state': process_state,
                'token_status': token_status,
                'ts_iso': ts_iso
            }

            line = json.dumps(heartbeat, sort_keys=True,
                              separators=(',', ':'))
            print(line, flush=True)

            if args.log_file:
                try:
                    with open(args.log_file, 'a') as f:
                        f.write(line + '\n')
                except Exception:
                    pass

            if args.once:
                break
            if args.max_beats is not None and beat >= args.max_beats:
                break
            time.sleep(args.interval_seconds)
    except KeyboardInterrupt:
        pass

    return 0


if __name__ == '__main__':
    sys.exit(main())
