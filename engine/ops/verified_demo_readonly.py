"""Legacy VRTC DEMO verification, read-only balance/proposal. No buy interface.

Not the DOT/new-API bridge. Construction performs no network or authentication.
The credential provider owns private-file access; never include its value in logs.
"""
import asyncio
from decimal import Decimal, InvalidOperation
from engine.data.deriv_client import DerivClient
from engine.ops.demo_guard import assert_demo_loginid

LEGACY_DEMO_ENDPOINT = 'wss://ws.derivws.com/websockets/v3'
PAIRS = frozenset({'frxEURUSD','frxGBPUSD','frxUSDJPY'})


class DemoVerificationError(RuntimeError):
    def __init__(self):
        super().__init__('demo_session_verification_failed')


class VerifiedDemoReadOnly:
    def __init__(self, client, *, token_provider, log=None):
        if (type(client) is not DerivClient or client.ws_url != LEGACY_DEMO_ENDPOINT
                or not callable(token_provider) or (log is not None and not callable(log))):
            raise DemoVerificationError()
        self.__client = client
        self.__token_provider = token_provider
        self.__log = log
        self.__verified = None
        self.__stopped = False
        self.__revision = 0
        self.__lock = asyncio.Lock()

    def __event(self, event):
        if self.__log:
            self.__log(event)

    def stop(self):
        self.__stopped = True
        self.__revision += 1
        self.__verified = None
        self.__event('demo_readonly_stopped')

    def __snapshot(self):
        if self.__stopped:
            raise DemoVerificationError()
        state = self.__client.readiness_state()
        auth = self.__client.auth_state()
        if not isinstance(auth, dict) or state.get('ready') is not True:
            raise DemoVerificationError()
        assert_demo_loginid(auth.get('loginid'))
        if (type(auth.get('is_virtual')) is not int or auth['is_virtual'] != 1
                or auth.get('currency') != 'USD'
                or auth.get('gen') != state.get('gen') or auth.get('epoch') != state.get('epoch')):
            raise DemoVerificationError()
        return (state['gen'], state['epoch'], auth['loginid'], self.__revision)

    async def __abort(self):
        self.__verified = None
        self.__client.token = ''
        self.__event('demo_readonly_verification_failed')
        try:
            await self.__client.close()
        except Exception:
            self.__event('demo_readonly_cleanup_failed')

    async def connect_and_verify(self):
        async with self.__lock:
            self.__verified = None
            revision = self.__revision
            try:
                if self.__stopped:
                    raise DemoVerificationError()
                # Close retires prior generation before a new credential is requested.
                await self.__client.close()
                await self.__client.connect()
                token = await self.__token_provider()
                if self.__stopped or revision != self.__revision or type(token) is not str or not token:
                    raise DemoVerificationError()
                self.__client.token = token
                response = await self.__client.authorize()
                snapshot = self.__snapshot()
                auth = response.get('authorize') if isinstance(response,dict) else None
                if (not isinstance(auth,dict) or type(auth.get('is_virtual')) is not int
                        or auth['is_virtual'] != 1 or auth.get('loginid') != snapshot[2]
                        or auth.get('currency') != 'USD' or revision != self.__revision):
                    raise DemoVerificationError()
                self.__verified = snapshot
                self.__event('demo_readonly_verified')
                return dict(environment='demo',currency='USD',verified=True,can_buy=False)
            except asyncio.CancelledError:
                await self.__abort()
                raise
            except Exception:
                await self.__abort()
                raise DemoVerificationError() from None
            finally:
                self.__client.token = ''

    async def __request(self, request):
        try:
            before = self.__snapshot()
            if before != self.__verified:
                raise DemoVerificationError()
            response = await self.__client.call(request)
            if self.__snapshot() != before or before != self.__verified:
                raise DemoVerificationError()
            if not isinstance(response,dict) or 'error' in response:
                raise DemoVerificationError()
            return response
        except asyncio.CancelledError:
            await self.__abort()
            raise
        except Exception:
            await self.__abort()
            raise DemoVerificationError() from None

    async def balance(self):
        async with self.__lock:
            response = await self.__request({'balance':1})
            try:
                value=response['balance']
                amount=Decimal(str(value['balance']))
                if value['currency']!='USD' or not amount.is_finite():
                    raise ValueError()
                if 'loginid' in value and value['loginid'] != self.__verified[2]:
                    raise ValueError()
                return dict(environment='demo',currency='USD',balance=str(amount),can_buy=False)
            except (KeyError,TypeError,ValueError,InvalidOperation):
                await self.__abort()
                raise DemoVerificationError() from None

    async def proposal(self, *, symbol, direction):
        if symbol not in PAIRS or direction not in {'CALL','PUT'}:
            raise DemoVerificationError()
        async with self.__lock:
            response=await self.__request(dict(proposal=1,amount=1,basis='stake',currency='USD',
                duration=15,duration_unit='m',symbol=symbol,contract_type=direction))
            try:
                value=response['proposal']
                ask=Decimal(str(value['ask_price']))
                payout=Decimal(str(value['payout']))
                if (type(value['id']) is not str or not value['id'] or ask!=1
                        or not payout.is_finite() or payout<=ask):
                    raise ValueError()
                return dict(environment='demo',symbol=symbol,direction=direction,
                            ask_price=str(ask),payout=str(payout),can_buy=False)
            except (KeyError,TypeError,ValueError,InvalidOperation):
                await self.__abort()
                raise DemoVerificationError() from None

    async def close(self):
        self.__verified=None
        self.__revision+=1
        self.__client.token=''
        await self.__client.close()
