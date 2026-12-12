"""Entrada portatil da DEMO longa (decisao do dono 19:37): DEMO-only no
PROPRIO runner - recusa REAL na inicializacao, sem nenhum ramo REAL.

Diferente de scripts/aceite_1_live_demo.py (uso duplo, REAL so pelo clique
do dono no app instalado), esta entrada NAO importa a factory de uso duplo
nem oferece opcao de ambiente: a sessao nasce SEMPRE com
expected_environment='demo' (fail-closed no proprio DemoReadOnlySession:
tipo/moeda/status conferidos na API e socket DEMO em toda conexao e
reconexao) e qualquer config REAL ativa e valida no work_root aborta ANTES
de criar a sessao (RealRecusado). Nada aqui desativa, altera ou apaga a
config REAL: so recusa rodar.

Cofre opaco: o token Deriv DEMO e lido pelo _windows_token(service,
username) (WinVaultKeyring / Credential Manager do usuario), nunca por
arquivo, env ou log.
"""
import argparse
from pathlib import Path

from engine.ops import real_config


class RealRecusado(RuntimeError):
    """Config REAL ativa e valida no work_root: a longa DEMO-only nao roda."""


def session_factory_demo_only(args, *, session_cls=None):
    """Factory DEMO-only para scripts.aceite_1_live_demo.run().

    Recusa REAL na inicializacao (RealRecusado) e devolve uma sessao
    DEMO pinnada; toda reconexao refaz a verificacao pela propria
    DemoReadOnlySession.connect_and_verify (ambiente/conta/socket DEMO).
    """
    from scripts.aceite_1_live_demo import (
        PAIRS, SYNTHETIC_SYMBOLS, _stake_config_ler, _windows_token)
    if session_cls is None:
        from engine.data.deriv_demo_readonly import DemoReadOnlySession
        session_cls = DemoReadOnlySession
    work_root = Path(getattr(args, 'work_root', '') or '.')
    if real_config.ativo_e_valido(real_config.carregar(work_root)):
        raise RealRecusado('real_config_ativo_no_work_root')
    args.expected_env = 'demo'
    stake_ativo, _ = _stake_config_ler(work_root)
    if getattr(args, 'synthetic_r100', False):
        fx_extra = fx_universo = None
        syn = SYNTHETIC_SYMBOLS
    elif getattr(args, 'universo_forex_25', False):
        from engine.data.forex_universe_20261112 import (
            FOREX_UNIVERSE_20261112)
        fx_extra = FOREX_UNIVERSE_20261112 - PAIRS
        fx_universo = FOREX_UNIVERSE_20261112
        syn = None
    else:
        fx_extra = fx_universo = syn = None
    return session_cls(
        token_provider=_windows_token(args.service, args.username),
        account_pin=args.pin, stake=stake_ativo,
        expected_environment='demo', extra_symbols=syn,
        forex_extra=fx_extra,
        reserve_universe=(fx_universo if fx_universo is not None else syn))


def monta_parser():
    """CLI da longa: NENHUMA opcao de ambiente/REAL existe aqui."""
    p = argparse.ArgumentParser(
        prog='longa_demo_portatil',
        description='DEMO longa portatil (DEMO-only; recusa REAL na '
                    'inicializacao)')
    p.add_argument('--runner-root', required=True)
    p.add_argument('--runner-commit', required=True)
    p.add_argument('--work-root', required=True)
    p.add_argument('--db-path', required=True)
    p.add_argument('--service', required=True)
    p.add_argument('--username', required=True)
    p.add_argument('--pin', required=True)
    p.add_argument('--llm-service', default='')
    p.add_argument('--llm-username', default='')
    p.add_argument('--max-minutes', type=int, required=True)
    p.add_argument('--stop-port', type=int, required=True)
    p.add_argument('--symbols', default=None)
    return p
