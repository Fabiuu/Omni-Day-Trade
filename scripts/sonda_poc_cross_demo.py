"""Sonda DEMO somente leitura para consultar contrato ja liquidado."""
import json
import asyncio
import os
import re
import sys


def main(env, *, session_cls=None, keyring_get=None, out=print) -> int:
    try:
        service = env.get('ODT_SONDA_SERVICE')
        username = env.get('ODT_SONDA_USERNAME')
        pin = env.get('ODT_SONDA_PIN')
        cid_value = env.get('ODT_SONDA_CID')
        cid = int(cid_value) if type(cid_value) is str and cid_value.isdecimal() else None
        if (type(service) is not str or not service or type(username) is not str
                or not username or type(pin) is not str or not pin
                or type(cid) is not int or cid <= 0):
            out('sonda=entrada_invalida')
            return 2
        if session_cls is None:
            from engine.data.deriv_demo_readonly import DemoReadOnlySession
            session_cls = DemoReadOnlySession
        if keyring_get is None:
            def keyring_get(service_name, user_name):
                from keyring.backends.Windows import WinVaultKeyring
                return WinVaultKeyring().get_password(service_name, user_name)

        async def token_provider():
            return keyring_get(service, username)

        session = session_cls(token_provider=token_provider, account_pin=pin,
                              expected_environment='demo')
        phase = 'connect'

        async def run():
            nonlocal phase
            try:
                await asyncio.wait_for(session.connect_and_verify(), 20)
                out('connect=ok')
                phase = 'poc'
                raw, rid = await asyncio.wait_for(
                    session._proposal_open_contract_message(cid), 15)
                data = json.loads(raw)['proposal_open_contract']
                status = data.get('status')
                sold = data.get('is_sold')
                out('poc=ok status={} is_sold={} tem_profit={} tem_sell_price={}'.format(
                    status if type(status) in (str, int, float) else None,
                    sold if sold in (0, 1) else None,
                    'profit' in data, 'sell_price' in data))
                return 0
            except Exception as exc:
                requisito = getattr(exc, 'requisito', None)
                if type(requisito) is not str or not re.fullmatch(r'[A-Z0-9_]{2,64}', requisito):
                    requisito = None
                out('{}=erro classe={} codigo={} requisito={}'.format(
                    phase, type(exc).__name__, getattr(exc, 'codigo', None), requisito))
                return 1
            finally:
                try:
                    await asyncio.wait_for(session.close(), 6)
                except Exception:
                    pass
        return asyncio.run(run())
    except Exception as exc:
        requisito = getattr(exc, 'requisito', None)
        if type(requisito) is not str or not re.fullmatch(r'[A-Z0-9_]{2,64}', requisito):
            requisito = None
        out('connect=erro classe={} codigo={} requisito={}'.format(
            type(exc).__name__, getattr(exc, 'codigo', None), requisito))
        return 1


if __name__ == '__main__':
    sys.exit(main(os.environ))
