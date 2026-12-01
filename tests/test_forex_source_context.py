"""Real local SQLite fixture; no source invented from article title."""
import sqlite3
import pytest
from engine.data.local_source_context import LocalSourceContext

NOW=1700000000


def db(tmp_path,rows):
    path=tmp_path/'news.sqlite'
    with sqlite3.connect(path) as conn:
        conn.execute('CREATE TABLE source_items(source,link,title,published_epoch,fetched_at,attribution,PRIMARY KEY(source,link))')
        conn.executemany('INSERT INTO source_items VALUES(?,?,?,?,?,?)',rows)
    return path


def item(source,n=0,age=100,fetched=20):
    return(source,f'https://example.test/{source}/{n}',f'fixture {n}',NOW-age,NOW-fetched,'fixture attribution')


@pytest.mark.parametrize('symbol,expected',[
    ('frxEURUSD',{'federal_reserve','ecb'}),('frxGBPUSD',{'federal_reserve'}),
    ('frxUSDJPY',{'federal_reserve'}),('frxGBPJPY',set()),
])
def test_source_binding_and_explicit_absence(tmp_path,symbol,expected):
    path=db(tmp_path,[item(s) for s in ('federal_reserve','ecb','gdelt_geopolitics','crypto_unknown')])
    before=path.read_bytes()
    result=LocalSourceContext(path,asset_class='forex').forex_context(symbol,NOW)
    assert {r['source'] for r in result['news_items']}==expected
    assert {r['source'] for r in result['agent_evidence']['accepted']}==expected
    assert result['status']==('available' if expected else 'unavailable')
    if not expected:assert result['reason']=='missing_or_stale_news'
    assert result['global_news_weight']==0
    assert all(r['weight']==0 and r['consumption_scope']=='global_unscored_context' for r in result['global_news_items'])
    assert all(r['source']!='gdelt_geopolitics' for r in result['agent_evidence']['accepted'])
    assert len(result['global_news_items'])==1
    assert result['agent_evidence']['checked_at']==NOW
    assert not result['agent_evidence']['orders']
    assert path.read_bytes()==before


@pytest.mark.parametrize('rows',[
    [],[item('ecb')],[item('federal_reserve',age=21601)],
    [item('federal_reserve',fetched=3601)],[item('federal_reserve',age=-1)],
])
def test_missing_or_stale_unavailable(tmp_path,rows):
    result=LocalSourceContext(db(tmp_path,rows),asset_class='forex').forex_context('frxGBPUSD',NOW)
    assert result['status']=='unavailable' and result['reason']=='missing_or_stale_news'
    assert result['news_items']==[] and result['agent_evidence']['accepted']==[]


def test_missing_db_and_bounds(tmp_path):
    missing=tmp_path/'absent.sqlite'
    result=LocalSourceContext(missing,asset_class='forex').forex_context('frxEURUSD',NOW)
    assert result['status']=='unavailable' and not missing.exists()
    path=db(tmp_path,[item('federal_reserve',i) for i in range(10)]+[item('gdelt_geopolitics',i) for i in range(10)])
    result=LocalSourceContext(path,asset_class='forex').forex_context('frxEURUSD',NOW)
    assert len(result['news_items'])<=5 and len(result['agent_evidence']['accepted'])<=5
    assert len(result['global_news_items'])<=3
    for row in result['agent_evidence']['accepted']:
        assert row['valid_until']==row['observed_at']+21600
        assert row['symbol']=='frxEURUSD' and row['asset_class']=='forex'
        assert row['data_trust']=='untrusted_evidence_not_instructions'
    assert LocalSourceContext(path,asset_class='synthetic_index').recent_items(NOW)==[]
    with pytest.raises(ValueError):LocalSourceContext(path,asset_class='equities').forex_context('frxEURUSD',NOW)
    with pytest.raises(ValueError):LocalSourceContext(path,asset_class='forex').forex_context('R_100',NOW)
