import json
from datetime import datetime,timezone
from engine.jobs.ecosystem_health import ecosystem_health
NOW=1794082800

def test_unconfigured_or_missing_not_ready(tmp_path):
    r=ecosystem_health(now=NOW)
    assert r['news']['active_fresh_count']==0 and not r['fully_integrated']
    assert not r['orders_enabled'] and not r['calibrated']

def test_collection_health_not_publication_freshness_or_model_ready(tmp_path):
    p=tmp_path/'news.json';p.write_text(json.dumps(dict(active=True,checked_at=datetime.fromtimestamp(NOW,timezone.utc).isoformat(),sources=dict(fed=dict(status='ok',last_success=NOW-1),gdelt=dict(status='latched_http_429',last_success=NOW-1)))))
    r=ecosystem_health(now=NOW,news_path=p)
    assert r['news']['active_fresh_count']==1
    assert not r['fully_integrated'] and r['source_context']['signal_news_not_applicable']
    assert ecosystem_health(now=NOW+3600,news_path=p)['news']['active_fresh_count']==0

def test_future_or_invalid_status_fails_closed(tmp_path):
    p=tmp_path/'macro.json';p.write_text(json.dumps(dict(generated_at=NOW+1)))
    assert ecosystem_health(now=NOW,macro_path=p)['macro']['status']=='stale'
    p.write_text('not json')
    assert ecosystem_health(now=NOW,macro_path=p)['macro']['status']=='invalid'


def test_context_expiry_is_stricter_than_collection_health(tmp_path):
    p=tmp_path/'context.json'
    p.write_text(json.dumps(dict(generated_at=NOW-899,valid_until=NOW+1)))
    assert ecosystem_health(now=NOW,context_path=p)['source_context']['status']=='fresh'
    assert ecosystem_health(now=NOW+1,context_path=p)['source_context']['status']=='stale'
    for body in (dict(generated_at=NOW-1000,valid_until=NOW+1000),
                 dict(generated_at=NOW),dict(generated_at=NOW-1,valid_until=True),
                 dict(generated_at=NOW+1,valid_until=NOW+901)):
        p.write_text(json.dumps(body))
        assert ecosystem_health(now=NOW,context_path=p)['source_context']['status']=='stale'
