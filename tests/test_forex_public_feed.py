import json
from datetime import datetime,timezone
import pytest
from engine.data.forex_public_feed import ForexPublicFeed,ForexPublicConfig,PAIRS
from engine.data.current_public_contract import CurrentPublicConfig
from engine.data.current_public_stream import StreamStopped,tick_subscription_request
from test_forex_run_cycle_gate import enabled
NOW=1700000040  # divisible by60

def tick(f,epoch=NOW):return dict(msg_type='tick',req_id=2,echo_req=f.requests()[1],subscription=dict(id='fixture'),tick=dict(symbol=f.config.symbol,epoch=epoch,quote=1.2))
def candles(f,now=NOW):
    epoch=now-now%60
    return dict(msg_type='candles',req_id=1,echo_req=f.requests()[0],candles=[dict(epoch=e,open=1.,high=2.,low=.5,close=1.1) for e in (epoch-120,epoch-60,epoch)])
def seed(f,now=NOW,mono=100):
    f.ingest_candles(candles(f,now),datetime.fromtimestamp(now,timezone.utc));f.ingest_tick(json.dumps(tick(f,now)),received_epoch=now,monotonic_now=mono)

@pytest.mark.parametrize('pair',PAIRS)
def test_shared_candles_and_tick_snapshots(pair):
    f=ForexPublicFeed(pair);seed(f);s=f.snapshot(NOW,100)
    assert s['snapshot_status']=='available' and s['candle_age_s']==0
    assert s['candle_batch'].excluded_open_count==1 and len(s['candle_batch'].closed)==2
    assert f.snapshot(NOW+60,160)['snapshot_status']=='available'
    assert f.snapshot(NOW+60.001,160.001)['snapshot_status']=='unavailable'
    assert f.forget_request()==dict(forget='fixture',req_id=3)
    with pytest.raises(ValueError):CurrentPublicConfig(symbol=pair)
    assert tick_subscription_request()['ticks']=='R_100'

@pytest.mark.parametrize('mutate',[
 lambda r:r.update(req_id=True),lambda r:r.update(msg_type='buy'),lambda r:r['echo_req'].update(ticks='R_100'),
 lambda r:r['tick'].update(symbol='R_100'),lambda r:r['tick'].update(epoch=True),lambda r:r['tick'].update(quote=True),
 lambda r:r['tick'].update(quote=float('nan')),lambda r:r['tick'].update(epoch=NOW+1),lambda r:r.update(error={}),
 lambda r:r.update(subscription=dict(id='')),
])
def test_bad_tick_latches(mutate):
    f=ForexPublicFeed(PAIRS[0]);r=tick(f);mutate(r)
    with pytest.raises(StreamStopped):f.ingest_tick(json.dumps(r),received_epoch=NOW,monotonic_now=100)
    with pytest.raises(StreamStopped):seed(f)

@pytest.mark.parametrize('raw',['bad','x'*65537])
def test_bad_raw(raw):
    f=ForexPublicFeed(PAIRS[0])
    with pytest.raises(StreamStopped):f.ingest_tick(raw,received_epoch=NOW,monotonic_now=100)

@pytest.mark.parametrize('kind',['duplicate','subscription','clock','duration','frames','bytes'])
def test_limits(kind):
    f=ForexPublicFeed(PAIRS[0]);seed(f);r=tick(f,NOW+1);mono=101
    if kind=='duplicate':r=tick(f)
    if kind=='subscription':r['subscription']['id']='changed'
    if kind=='clock':mono=99
    if kind=='duration':mono=1300
    if kind=='frames':f.frames=f.MAX_FRAMES
    if kind=='bytes':f.bytes=f.MAX_BYTES
    with pytest.raises(StreamStopped):f.ingest_tick(json.dumps(r),received_epoch=NOW+1,monotonic_now=mono)

@pytest.mark.parametrize('kwargs',[dict(symbol='R_100'),dict(symbol='frxEURUSD',count=101),dict(symbol='frxEURUSD',granularity_s=True),dict(symbol='frxEURUSD',endpoint='wss://example.test')])
def test_bad_configs(kwargs):
    with pytest.raises(ValueError):ForexPublicConfig(**kwargs)

@pytest.mark.asyncio
async def test_real_wrappers_prep_and_final_fresh_candles():
    o,c,buy=enabled();f=ForexPublicFeed(PAIRS[0]);seed(f);clock=[NOW,100]
    o.clock=lambda:datetime.fromtimestamp(clock[0],timezone.utc);o.forex_monotonic=lambda:clock[1]
    base=o.forex_cycle_input
    def provider():
        snapshot=f.snapshot(*clock);assert snapshot['snapshot_status']=='available'
        return dict(base,timing=dict(next_entry_ms=(NOW+900)*1000,candle_asof_ms=(snapshot['candle_batch'].closed[-1].epoch+60)*1000))
    o.forex_cycle_input=provider;await o.run_cycle();assert len(c.calls)==6
    clock[:]=[NOW+840,940];seed(f,clock[0],clock[1]);c.response=json.dumps(dict(direction='PUT',confidence=.5,rationale='fresh feed final'))
    await o.run_cycle();assert len(c.calls)==12 and buy.buy.call_count==0
    rows=[json.loads(x[0])for x in o.conn.execute("SELECT payload FROM journal WHERE kind='forex_directional_hold'")]
    assert [r['phase']for r in rows]==['prep','final'] and len(rows[-1]['missing'])==5

@pytest.mark.parametrize('value',[True,float('nan'),float('inf')])
def test_invalid_clock_latches(value):
    f=ForexPublicFeed(PAIRS[0])
    with pytest.raises(StreamStopped):f.ingest_tick(json.dumps(tick(f)),received_epoch=NOW,monotonic_now=value)
    assert f.stopped_reason

def test_invalid_candle_latches_and_empty_closed_unavailable():
    f=ForexPublicFeed(PAIRS[0]);r=candles(f);r['candles']=r['candles'][-1:]
    f.ingest_candles(r,datetime.fromtimestamp(NOW,timezone.utc));f.ingest_tick(json.dumps(tick(f)),received_epoch=NOW,monotonic_now=100)
    assert f.snapshot(NOW,100)['snapshot_status']=='unavailable'
    r=candles(f);r['candles'][0]['high']=.1
    with pytest.raises(StreamStopped):f.ingest_candles(r,datetime.fromtimestamp(NOW,timezone.utc))

@pytest.mark.parametrize('seconds',[900,1200,1800,2100])
def test_duration_accepted(seconds):
    f=ForexPublicFeed(PAIRS[0],duration_s=seconds)
    assert f.duration_s==seconds

@pytest.mark.parametrize('seconds',[899,2101,True,2100.0])
def test_duration_rejected(seconds):
    with pytest.raises(ValueError):ForexPublicFeed(PAIRS[0],duration_s=seconds)


def history_frame(f,now=NOW,count=None):
    request=f.requests()[0];n=request['count'] if count is None else count
    epoch=now-now%60
    return dict(msg_type='candles',req_id=1,echo_req=request,candles=[
        dict(epoch=epoch-60*i,open=1.,high=2.,low=.5,close=1.1) for i in range(n-1,-1,-1)])


def test_history100_bootstrap_incremental_bounded_and_legacy_unchanged():
    f=ForexPublicFeed(PAIRS[0],history_count=100)
    assert f.requests()[0]['count']==100 and ForexPublicFeed(PAIRS[0]).requests()[0]['count']==3
    assert CurrentPublicConfig().count==3
    with pytest.raises(ValueError):CurrentPublicConfig(count=100)
    first=f.ingest_candles(history_frame(f),datetime.fromtimestamp(NOW,timezone.utc))
    assert len(first.closed)==99 and first.received_count==100 and first.excluded_open_count==1
    assert f.requests()[0]['count']==2
    for i in range(1,5):
        now=NOW+60*i
        f.ingest_candles(history_frame(f,now),datetime.fromtimestamp(now,timezone.utc))
    assert len(f.batch.closed)==100 and f.batch.received_count==2
    epochs=[c.epoch for c in f.batch.closed]
    assert len(set(epochs))==100 and all(b-a==60 for a,b in zip(epochs,epochs[1:]))
    saved=f.batch.closed
    f.ingest_candles(history_frame(f,NOW+240),datetime.fromtimestamp(NOW+240,timezone.utc))
    assert f.batch.closed==saved  # Identical repeat never renews candle epoch.
    f.ingest_tick(json.dumps(tick(f,NOW+240)),received_epoch=NOW+240,monotonic_now=100)
    assert f.snapshot(NOW+300.001,160.001)['snapshot_status']=='unavailable'


@pytest.mark.parametrize('bad',['revised','gap','old','echo','oversize','identity'])
def test_history100_bad_increment_latches_without_cache_mutation(bad):
    f=ForexPublicFeed(PAIRS[0],history_count=100)
    f.ingest_candles(history_frame(f),datetime.fromtimestamp(NOW,timezone.utc));saved=f.batch
    now=NOW+60;r=history_frame(f,now)
    if bad=='revised':
        now=NOW;r=history_frame(f,now);r['candles'][0]['close']=1.2
    if bad=='gap':now=NOW+180;r=history_frame(f,now)
    if bad=='old':now=NOW-60;r=history_frame(f,now)
    if bad=='echo':r['echo_req']['count']=100
    if bad=='oversize':r=history_frame(f,now,count=3)
    if bad=='identity':r['echo_req']['ticks_history']=PAIRS[1]
    with pytest.raises(StreamStopped):f.ingest_candles(r,datetime.fromtimestamp(now,timezone.utc))
    assert f.batch==saved
    with pytest.raises(StreamStopped):f.snapshot(now,100)


def test_history100_bootstrap_gap_rejected():
    f=ForexPublicFeed(PAIRS[0],history_count=100);r=history_frame(f);r['candles'].pop(20)
    with pytest.raises(StreamStopped,match='candle_gap'):
        f.ingest_candles(r,datetime.fromtimestamp(NOW,timezone.utc))
    assert f.batch is None

@pytest.mark.parametrize('duration',[1800,2100])
def test_duration_limit_latches_at_exact_boundary(duration):
    """At mono=start+duration raises StreamStopped duration_limit; subsequent calls still raise."""
    f = ForexPublicFeed(PAIRS[0], duration_s=duration)
    now = NOW
    mono = 100
    # Seed with initial data
    f.ingest_candles(candles(f, now), datetime.fromtimestamp(now, timezone.utc))
    f.ingest_tick(json.dumps(tick(f, now)), received_epoch=now, monotonic_now=mono)
    # Just before limit: mono = start + duration - 0.001
    snap = f.snapshot(now, mono + duration - 0.001)
    assert snap['snapshot_status'] == 'unavailable'  # stale data, not stopped
    # At exact limit: mono = start + duration
    with pytest.raises(StreamStopped, match='duration_limit'):
        f.snapshot(now, mono + duration)
    # Subsequent call even with earlier time still raises (latched)
    with pytest.raises(StreamStopped, match='duration_limit'):
        f.snapshot(now, mono + duration - 1)

def test_2100_duration_bounded_buffers_candles_and_ticks():
    """2100s duration feed: history caps at 100 candles, ticks cap at 512."""
    f = ForexPublicFeed(PAIRS[0], duration_s=2100, history_count=100)
    now = NOW

    # History buffer: bootstrap + incremental up to 100
    f.ingest_candles(history_frame(f, now), datetime.fromtimestamp(now, timezone.utc))
    assert len(f.batch.closed) == 99  # 100 requested - 1 excluded open
    # Incremental every 60s (candle ingest doesn't advance mono/tick clock)
    for i in range(1, 37):  # 36 more increments -> capped at 100
        f.ingest_candles(history_frame(f, now + 60 * i), datetime.fromtimestamp(now + 60 * i, timezone.utc))
    assert len(f.batch.closed) == 100  # capped at history_count=100
    # Verify 100 unique consecutive epochs
    epochs = [c.epoch for c in f.batch.closed]
    assert len(set(epochs)) == 100
    assert all(b - a == 60 for a, b in zip(epochs, epochs[1:]))
    # Latest epoch should be the most recent incremental (feed keeps latest)
    assert epochs[-1] > epochs[0]

    # Tick buffer: 600 consecutive ticks within 2100s, mono advances
    mono = 100
    for i in range(600):
        epoch = now + i
        f.ingest_tick(json.dumps(tick(f, epoch)), received_epoch=epoch, monotonic_now=mono + i)
    assert len(f.ticks) == 512  # capped at MAXLEN 512
    # Oldest tick should be now + 88 (600 - 512 = 88)
    assert f.ticks[0][0] == now + 88
    assert f.ticks[-1][0] == now + 599
    # No frame/byte limits hit (default limits are generous)
    assert f.frames == 600
    assert f.bytes < f.MAX_BYTES


def test_reconnect_refaz_snapshot_completo_e_preenche_gap_de_verdade():
    # v22x 9e (Driver 05:02/decisão registrada): apos reset_para_reconnect a
    # proxima assinatura pede o SNAPSHOT COMPLETO (ticks_history
    # style=candles, count total); o merge validado preenche a lacuna da
    # queda DE VERDADE e o ciclo libera. Sem reset: incremental de 2
    # (legado byte-identico).
    f=ForexPublicFeed(PAIRS[0],history_count=100)
    f.ingest_candles(history_frame(f),datetime.fromtimestamp(NOW,timezone.utc))
    assert f.requests()[0]['count']==2  # legado: incremental
    f.reset_para_reconnect()
    assert f.requests()[0]['count']==100  # snapshot completo
    assert f.requests()[0]['count']==2    # flag consumida
    # Queda de 4 minutos: o snapshot cobre a lacuna; merge contiguo.
    f.reset_para_reconnect()
    now2=NOW+240
    req=f.requests()[0]
    assert req['count']==100 and req['style']=='candles' and req['end']=='latest'
    epoch=now2-now2%60
    frame=dict(msg_type='candles',req_id=1,echo_req=req,candles=[
        dict(epoch=epoch-60*i,open=1.,high=2.,low=.5,close=1.1) for i in range(99,-1,-1)])
    f.ingest_candles(frame,datetime.fromtimestamp(now2,timezone.utc))
    epochs=[c.epoch for c in f.batch.closed]
    assert len(set(epochs))==len(epochs)==100
    assert all(b-a==60 for a,b in zip(epochs,epochs[1:]))
    assert epochs[-1]==now2-60  # lacuna preenchida ate a ultima fechada


def test_reconnect_gap_maior_que_a_janela_segue_fatal():
    # 9e: gap NAO preenchido de verdade (fora da janela de 100 barras) =
    # candle_gap como hoje (fail-closed; quem relança e o processo novo).
    f=ForexPublicFeed(PAIRS[0],history_count=100)
    f.ingest_candles(history_frame(f),datetime.fromtimestamp(NOW,timezone.utc))
    saved=f.batch
    f.reset_para_reconnect()
    now2=NOW+100*60+240  # lacuna alem do alcance do snapshot
    req=f.requests()[0]
    epoch=now2-now2%60
    frame=dict(msg_type='candles',req_id=1,echo_req=req,candles=[
        dict(epoch=epoch-60*i,open=1.,high=2.,low=.5,close=1.1) for i in range(99,-1,-1)])
    with pytest.raises(StreamStopped,match='candle_gap'):
        f.ingest_candles(frame,datetime.fromtimestamp(now2,timezone.utc))
    assert f.batch==saved  # nada mutado na recusa


def test_reconnect_snapshot_com_barra_revisada_segue_fatal():
    # 9e: no snapshot completo, barra ANTIGA divergente = candle_revised
    # (a flexibilizacao e so de faixa etaria, NUNCA de identidade).
    f=ForexPublicFeed(PAIRS[0],history_count=100)
    f.ingest_candles(history_frame(f),datetime.fromtimestamp(NOW,timezone.utc))
    saved=f.batch
    f.reset_para_reconnect()
    now2=NOW+240
    req=f.requests()[0]
    epoch=now2-now2%60
    frame=dict(msg_type='candles',req_id=1,echo_req=req,candles=[
        dict(epoch=epoch-60*i,open=1.,high=2.,low=.5,close=1.1) for i in range(99,-1,-1)])
    frame['candles'][10]['close']=1.9  # reescreve barra ja conhecida (OHLC valido)
    with pytest.raises(StreamStopped,match='candle_revised'):
        f.ingest_candles(frame,datetime.fromtimestamp(now2,timezone.utc))
    assert f.batch==saved


def test_reconnect_snapshot_com_cauda_regressa_segue_fatal():
    # 9e: snapshot cujo ultimo fechado e MAIS VELHO que a cauda atual =
    # candle_regressed (cheque pre-merge intacto no caminho de snapshot).
    f=ForexPublicFeed(PAIRS[0],history_count=100)
    f.ingest_candles(history_frame(f),datetime.fromtimestamp(NOW,timezone.utc))
    saved=f.batch
    f.reset_para_reconnect()
    now2=NOW-120  # resposta atrasada (relogio do broker regrediu)
    req=f.requests()[0]
    epoch=now2-now2%60
    frame=dict(msg_type='candles',req_id=1,echo_req=req,candles=[
        dict(epoch=epoch-60*i,open=1.,high=2.,low=.5,close=1.1) for i in range(99,-1,-1)])
    with pytest.raises(StreamStopped,match='candle_regressed'):
        f.ingest_candles(frame,datetime.fromtimestamp(now2,timezone.utc))
    assert f.batch==saved
