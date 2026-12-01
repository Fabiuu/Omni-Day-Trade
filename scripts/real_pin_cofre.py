"""Grava o PIN (loginid da conta REAL) no cofre DPAPI do PC.

Roda SO no PC do host, por humano, com digitacao oculta. O PIN nunca
vai para argumento, log, arquivo texto ou site. Fora do Windows falha
fechado (nada gravado)."""
from __future__ import annotations

import getpass
import os
import sys


def main() -> int:
    from engine.ops.secret_store import SecretStore, SecretStoreUnavailable
    base = os.environ.get('OMNI_SECRET_DIR') or os.path.join(
        os.environ.get('LOCALAPPDATA') or os.path.expanduser('~'),
        'OmniDayT', 'secrets')
    try:
        store = SecretStore(base)
    except SecretStoreUnavailable:
        print('cofre_indisponivel_nada_gravado')
        return 2
    pin = getpass.getpass('PIN da conta REAL (oculto): ').strip()
    if not pin:
        print('pin_vazio_nada_gravado')
        return 1
    store.store('real_pin', pin)
    print('real_pin_gravado_no_cofre')
    return 0


if __name__ == '__main__':
    sys.exit(main())
