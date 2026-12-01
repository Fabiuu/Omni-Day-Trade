"""v22x37g: message curta redigida da Deriv + api_error sobrevive ao clear."""
import re
import pytest
from pathlib import Path

import scripts.aceite_1_live_demo as runner

SRC = Path(runner.__file__).read_text(encoding='utf-8')


def test_msg_curta_redige_url_token_e_limita():
    m = runner._msg_curta_deriv(
        'Rate limit https://x.example/p?k=1  token ABCDEFGHIJKLMNOPQRSTUVWXYZ0123 fim'
        ' ' + 'z' * 200)
    assert len(m) <= 80
    assert 'http' not in m and 'ABCDEFGHIJKLMNOPQRSTUVWXYZ' not in m
    assert '<url>' in m and '<red>' in m


def test_msg_curta_tolera_none_e_tipos_estranhos():
    assert runner._msg_curta_deriv(None) == 'None'
    assert runner._msg_curta_deriv({'a': 1}) != ''


def test_campos_na_allowlist_hook_e_preservados_no_clear():
    for campo in ('api_error_total', 'api_error_ultimo',
                  'api_error_msg_ultimo'):
        assert len(re.findall("'%s'" % campo, SRC)) >= 4, campo
    assert "diag['api_error_msg_ultimo']" in SRC


def test_forma_candles_so_numeros_e_stop_registra_forma():
    import json
    from datetime import datetime, timezone
    from engine.data.forex_public_feed import (ForexPublicFeed, PAIRS,
                                               _forma_candles)
    from engine.data.current_public_stream import StreamStopped
    resp = dict(msg_type='candles', req_id=1, candles=[
        dict(epoch=120, open='x', high='x', low='x', close='x'),
        dict(epoch=181, open='x', high='x', low='x', close='x')])
    forma = _forma_candles(resp, 100)
    assert forma == dict(count_req=100, rows=2, primeiro_epoch=120,
                         ultimo_epoch=181, desalinhados=1, tem_erro=False,
                         tem_subscription=False)
    f = ForexPublicFeed(PAIRS[0])
    with pytest.raises(StreamStopped):
        f.ingest_candles(resp, datetime.fromtimestamp(1000, timezone.utc))
    assert f.stopped_reason == 'invalid_candles'
    assert f.last_stop_response['forma']['rows'] == 2
    assert 'x' not in json.dumps(f.last_stop_response)


def test_retry_snapshot_unico_por_conexao_e_segunda_falha_para():
    from datetime import datetime, timezone
    from engine.data.forex_public_feed import ForexPublicFeed, PAIRS
    from engine.data.current_public_stream import StreamStopped
    bad = dict(msg_type='candles', req_id=1, candles=[
        dict(epoch=120, open='x', high='x', low='x', close='x'),
        dict(epoch=181, open='x', high='x', low='x', close='x')])
    agora = datetime.fromtimestamp(1000, timezone.utc)
    f = ForexPublicFeed(PAIRS[0], duration_s=2100, history_count=100)
    assert f.retry_snapshot_unico() is None  # sem stop: nada a fazer
    with pytest.raises(StreamStopped):
        f.ingest_candles(bad, agora)
    rq = f.retry_snapshot_unico()
    assert rq['count'] == 100 and rq['ticks_history'] == PAIRS[0]
    assert f.stopped_reason is None and f.snapshot_retry_total == 1
    with pytest.raises(StreamStopped):  # mesma falha: para igual hoje
        f.ingest_candles(bad, agora)
    assert f.stopped_reason == 'invalid_candles'
    assert f.retry_snapshot_unico() is None  # so um por conexao
    f.reset_para_reconnect()
    with pytest.raises(StreamStopped):
        f.ingest_candles(bad, agora)
    assert f.retry_snapshot_unico() is not None  # conexao nova, novo retry


def test_retry_snapshot_wiring_no_pump():
    src = (Path(runner.__file__)).read_text(encoding='utf-8')
    assert 'retry_snapshot_unico()' in src
    assert src.count("'snapshot_retry_total'") >= 4
