"""v22x19 (Driver 08:06 achado 1 + decisão registrada): entrypoint
STANDALONE versionado do relay painel Vercel <-> Windows via Supabase.

PC OUTBOUND ONLY: empurra status/trades/erros e faz polling de comandos
assinados. DEFAULT OFF: sem ODT_RELAY_ENABLED=1 sai sem abrir socket.
Segredos: env SUPABASE_URL/SUPABASE_RELAY_KEY/ODT_RELAY_HMAC_SECRET,
completados do Credential Manager (servico ODT_CFG_RELAY) quando
ausentes - NUNCA em log/Git. Falha de rede/relay NUNCA derruba o
contínuo: este processo e independente do runner.

Uso: python scripts/relay_demo_continuo.py --work-root <dir> [--interval 15]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from engine.application.forex_demo_relay import relay_configurado, relay_loop
from engine.ops.durable_json import OwnerLease, StatusOwnerBusy

_LEASE_VIVA = []  # mantem a posse fora do alcance do GC (bug 12)


def main(argv=None):
    p = argparse.ArgumentParser(description='Relay standalone ODT (default OFF)')
    p.add_argument('--work-root', required=True)
    p.add_argument('--interval', type=float, default=15.0)
    args = p.parse_args(argv)
    cfg = relay_configurado()
    if cfg is None:
        # Sem segredo algum no log: so o FATO de estar desligado.
        print(json.dumps({'relay': 'disabled',
                          'motivo': 'envs_ausentes_ou_desligado'},
                         sort_keys=True))
        return 0
    # Bug 12: instancia unica do relay por work-root. Sem posse, o relay
    # antigo (orfao de bandeja anterior) e o novo empurravam status e
    # consumiam comandos em duplicidade. O SO solta a posse na morte do
    # processo; duplicado sai limpo sem abrir socket.
    try:
        lease = OwnerLease(Path(args.work_root)
                           / 'relay-continuo').acquire()
    except (StatusOwnerBusy, OSError):
        print(json.dumps({'relay': 'duplicado',
                          'motivo': 'instancia_ja_ativa'}, sort_keys=True))
        return 0
    _LEASE_VIVA.clear()
    _LEASE_VIVA.append(lease)
    host = cfg['url'].split('//', 1)[-1].split('/', 1)[0]
    print(json.dumps({'relay': 'start', 'host': host,
                      'interval_s': args.interval}, sort_keys=True))
    stop_flag = {'stop': False}
    try:
        return 0 if asyncio.run(relay_loop(
            args.work_root, stop_flag,
            interval_s=args.interval)) == 'stopped' else 0
    except KeyboardInterrupt:
        print(json.dumps({'relay': 'stopped', 'motivo': 'sigint'},
                         sort_keys=True))
        return 0


if __name__ == '__main__':
    sys.exit(main())
