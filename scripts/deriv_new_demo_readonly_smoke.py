"""Manual read-only smoke. PAT stays in Windows Credential Manager and memory.

Run only when the owner/Driver has selected the isolated host checkout.
Prompts are non-secret entry labels and account pin, never the PAT itself.
"""
import asyncio
import json
import sys
from datetime import datetime,timezone
from pathlib import Path

if __package__ in (None,''):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from engine.data.deriv_demo_readonly import DemoReadOnlySession,DemoReadOnlyError


async def smoke(*,token_provider,account_pin,log=None):
    session=DemoReadOnlySession(token_provider=token_provider,account_pin=account_pin,log=log)
    try:
        auth=await session.connect_and_verify()
        balance=await session.balance()
        quote=await session.proposal(symbol='frxEURUSD',direction='CALL')
        return dict(status='readonly_smoke_passed',authenticated=auth,
            balance=balance,proposal=quote,orders_sent=0,can_buy=False,
            reception_acceptance_1=False,finished_at=datetime.now(timezone.utc).isoformat())
    finally:
        await session.close()


def main():
    if sys.platform!='win32':
        print('{"status":"windows_credential_manager_required","orders_sent":0}')
        return 2
    # Only metadata for existing private credential entry. Do not ask for PAT input.
    service=input('Existing Credential Manager service label (not PAT): ').strip()
    username=input('Existing Credential Manager user label (not PAT): ').strip()
    pin=input('Expected existing DEMO account ID (not PAT): ').strip()
    if not service or not username or not pin:
        print('{"status":"private_configuration_missing","orders_sent":0}')
        return 2
    async def provider():
        from keyring.backends.Windows import WinVaultKeyring
        return WinVaultKeyring().get_password(service,username)
    try:
        result=asyncio.run(smoke(token_provider=provider,account_pin=pin))
        print(json.dumps(result,allow_nan=False))
        return 0
    except (Exception,KeyboardInterrupt):
        # Never print tracebacks, response bodies, URLs or credential material.
        print('{"status":"readonly_smoke_failed","orders_sent":0,"can_buy":false}')
        return 1


if __name__=='__main__':
    raise SystemExit(main())
