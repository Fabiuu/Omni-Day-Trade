"""Adaptador do launcher instalado para um segmento CI exclusivamente DEMO."""
import argparse
import asyncio
import hashlib
import json
import os
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path


def janela(valor, minutos, agora):
    if not valor.endswith('Z'):
        raise ValueError('janela_utc_obrigatoria')
    inicio = int(datetime.fromisoformat(valor).timestamp())
    if inicio % 900 or minutos not in (15, 210) or not -300 <= inicio - agora <= 1800:
        raise ValueError('janela_fora_da_grade_ou_dos_limites')
    return inicio, inicio + minutos * 60


def checkpoint(path, *, build, exe, inicio, fim, parte, totais):
    obj = dict(schema=1, build=build, exe_sha256=exe, inicio_utc=inicio,
               fim_utc=fim, parte=parte, totais=totais)
    raw = (json.dumps(obj, sort_keys=True, separators=(',', ':')) + '\n').encode()
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def valida_checkpoint(path, esperado, build, exe, inicio):
    raw = path.read_bytes()
    if len(raw) > 4096 or hashlib.sha256(raw).hexdigest() != esperado:
        raise ValueError('checkpoint_invalido')
    obj = json.loads(raw)
    if (set(obj) != {'schema', 'build', 'exe_sha256', 'inicio_utc', 'fim_utc', 'parte', 'totais'}
            or obj['schema'] != 1 or obj['parte'] != 'A' or obj['build'] != build
            or obj['exe_sha256'] != exe or type(obj['fim_utc']) is not int
            or type(obj['inicio_utc']) is not int or obj['fim_utc'] - obj['inicio_utc'] != 210 * 60
            or obj['fim_utc'] > inicio or set(obj['totais']) != {'settled', 'resolved_no_buy'}
            or any(type(v) is not int or v < 0 for v in obj['totais'].values())):
        raise ValueError('checkpoint_nao_corresponde_ao_segmento')


def le_totais(db):
    with closing(sqlite3.connect(db.resolve().as_uri() + '?mode=ro', uri=True)) as conn:
        if conn.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
            raise ValueError('sqlite_inconsistente')
        totais = {'settled': 0, 'resolved_no_buy': 0}
        for estado, n in conn.execute('SELECT state, count(*) FROM order_intents GROUP BY state'):
            if estado not in totais:
                raise ValueError('intent_nao_terminal')
            totais[estado] = n
        return totais


class ContaNaoVirtual(ValueError):
    pass


async def verifica_demo_virtual(session):
    """Reusa a sessao sem BUY: valida o tipo na API, OTP e socket DEMO."""
    try:
        auth = await session.connect_and_verify()
        if auth.get('account_type') == 'real':
            raise ContaNaoVirtual('sessao_virtual_nao_verificada')
        if (auth.get('environment') != 'demo' or auth.get('account_type') != 'demo'
                or auth.get('verified') is not True or auth.get('can_buy') is not False):
            raise ValueError('sessao_virtual_nao_verificada')
    finally:
        await session.close()


def verifica_longa_local(session):
    """Preflight sem ordens. Recebe somente a sessao virtual ja configurada.

    Nao retorna credencial, identificador, mensagem do provedor nem socket.
    O runner compravel nao e chamado daqui; uma sessao de execucao precisa
    revalidar o mesmo ambiente e conta antes de cada nova conexao.
    """
    try:
        asyncio.run(verifica_demo_virtual(session))
    except ContaNaoVirtual:
        return 'nao_virtual', False
    except Exception:
        return 'nao_confirmado', False
    return 'virtual', True


def run(args):
    raiz = args.install.resolve()
    sys.path.insert(0, str(raiz / 'app'))
    from engine.api.config_local import derivar_loginid_demo
    from engine.data.deriv_demo_readonly import DemoReadOnlySession
    from time import time

    if os.environ.get('OMNI_VALIDACAO_AMBIENTE') != 'demo':
        raise ValueError('ambiente_nao_demo')
    if (raiz / 'COMMIT').read_text().strip() != args.build:
        raise ValueError('build_instalado_diverge')
    janela(args.janela, 15 if args.ensaio else 210, time())
    if args.parte != 'A' or not args.ensaio:
        raise ValueError('sessao_segmentada_aguarda_rota_aprovada')
    if (raiz / 'data' / 'omni.db').exists() or (raiz / 'work' / 'config' / 'real.json').exists():
        raise ValueError('instalacao_nao_limpa')
    token = os.environ.pop('ODT_CI_DEMO_TOKEN', '')
    if not token:
        raise ValueError('credencial_dedicada_ausente')

    async def fornece_token():
        return token

    pin = derivar_loginid_demo(token, env={})
    asyncio.run(verifica_demo_virtual(DemoReadOnlySession(
        token_provider=fornece_token, account_pin=pin, expected_environment='demo',
    )))
    # Nao chama o launcher com possibilidade de BUY nem publica checkpoint
    # de segmento. O caminho de credencial para ordens exige outra decisao.


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--install', type=Path, required=True)
    p.add_argument('--build', required=True)
    p.add_argument('--janela', required=True)
    p.add_argument('--parte', choices=['A', 'B'], required=True)
    p.add_argument('--ensaio', action='store_true')
    args = p.parse_args()
    try:
        run(args)
    except ContaNaoVirtual:
        print('tipo_conta=nao_virtual decisao_guarda=abortar', file=sys.stderr)
        return 1
    except Exception:
        # Sem classificacao conclusiva, nao inferir tipo a partir de erro,
        # prefixo, identificador da conta ou mensagem do provedor.
        print('tipo_conta=nao_confirmado decisao_guarda=abortar', file=sys.stderr)
        return 1
    print('tipo_conta=virtual decisao_guarda=permitir_preflight_sem_ordens')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
