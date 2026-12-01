import pytest
from engine.jobs.macro_runtime import parse_selic
NOW=1794082800

def test_selic_units_scope_dates_and_provenance():
    r=parse_selic([dict(data='06/11/2026',valor='0.050788')],NOW)
    assert r[0]['unit']=='percent_per_day' and r[0]['series']==11
    assert r[0]['license']=='ODbL' and not r[0]['calibrated']

@pytest.mark.parametrize('raw',[[],[dict(data='08/11/2026',valor='1')],[dict(data='06/11/2026',valor='nan')],[dict(data='06/11/2026',valor='1')]*21,[dict(data='06/11/2026',valor=True)]])
def test_reject_bad_values_dates_and_unbounded(raw):
    with pytest.raises((ValueError,TypeError)):parse_selic(raw,NOW)
