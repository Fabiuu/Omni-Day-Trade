import pytest
from engine.data.extra_data_adapters import *
NOW=1794082800

@pytest.mark.asyncio
async def test_prepared_is_disabled_and_denial_latches():
    a=PublicMetricAdapter('https://example.invalid/metric',lambda d,now:[])
    with pytest.raises(ValueError):await a.refresh(None,now=NOW)
    class R:
        status_code=429
        async def __aenter__(self):return self
        async def __aexit__(self,*a):pass
    class C:
        calls=0
        def stream(self,*a,**k):self.calls+=1;return R()
    c=C();a.terms_verified=True
    assert await a.refresh(c,now=NOW)==[]
    assert await a.refresh(c,now=NOW+86400)==[]
    assert c.calls==1 and a.status=='latched_http_429'
