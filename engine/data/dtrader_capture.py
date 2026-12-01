"""Date+Time OHLC capture audit. Never guess market, timezone or final candle."""
import collections,csv,hashlib,io,json,math
from datetime import datetime
from engine.data.history_normalization import HistorySchema,normalize_csv,MAX_BYTES,MAX_ROWS

HEADER=('Date','Time','Open','High','Low','Close')


def audit_capture(data):
    if not isinstance(data,bytes) or len(data)>MAX_BYTES:raise ValueError('bounded CSV bytes required')
    reader=csv.DictReader(io.StringIO(data.decode('utf-8-sig'),newline=''),strict=True)
    if tuple(reader.fieldnames or ())!=HEADER:raise ValueError('exact Date,Time,Open,High,Low,Close header required')
    rows=[];times=[]
    for row in reader:
        if None in row or any(v is None for v in row.values()):raise ValueError('invalid row width')
        stamp=datetime.strptime(row['Date']+' '+row['Time'],'%Y-%m-%d %H:%M')
        raw=stamp.isoformat(timespec='minutes')
        if times and raw<times[-1]:raise ValueError('out-of-order timestamp')
        vals=[float(row[k]) for k in HEADER[2:]]
        o,h,l,c=vals
        if any(not math.isfinite(v) or v<=0 for v in vals) or h<max(o,c) or l>min(o,c) or h<l:raise ValueError('invalid OHLC')
        rows.append(row);times.append(raw)
        if len(rows)>MAX_ROWS:raise ValueError('row bound exceeded')
    if not rows:raise ValueError('empty capture')
    counts=collections.Counter(times);last=times[-1]
    repeated={t:n for t,n in counts.items() if n>1}
    if any(t!=last for t in repeated):raise ValueError('historical duplicate cannot be treated as forming final candle')
    # Always omit ALL last-time records, even if last appears only once.
    # Closedness cannot be proven from a final screenshot/export snapshot.
    usable=[r for r,t in zip(rows,times) if t!=last]
    if not usable:raise ValueError('no preceding unique candles')
    deltas=[int((datetime.fromisoformat(b)-datetime.fromisoformat(a)).total_seconds()) for a,b in zip(times,times[1:]) if a!=b]
    return dict(schema='omnidayt.dtrader_capture_audit.v1',source_sha256=hashlib.sha256(data).hexdigest(),
                rows=len(rows),unique_timestamps=len(counts),first_local=times[0],last_local=last,
                excluded_final_timestamp=last,excluded_final_rows=counts[last],candidate_closed_rows=len(usable),
                distinct_intervals_s=sorted(set(deltas)),repeated_timestamps=repeated,
                market_identity='missing',timezone='missing',bar_timestamp_semantics='unconfirmed',
                original_preserved=True,source_verified=False,calibrated=False),usable


def normalize_capture(data,*,symbol,asset_class,timezone,as_of,bar_open_confirmed=False):
    if not timezone:raise ValueError('confirmed display timezone required')
    if bar_open_confirmed is not True:raise ValueError('bar-open timestamp semantics must be confirmed')
    audit,rows=audit_capture(data)
    output=io.StringIO();writer=csv.writer(output);writer.writerow(['timestamp','open','high','low','close'])
    for r in rows:writer.writerow([r['Date']+'T'+r['Time']+':00',r['Open'],r['High'],r['Low'],r['Close']])
    schema=HistorySchema(symbol,asset_class,60,dict(timestamp='timestamp',open='open',high='high',low='low',close='close'),
                         'iso8601',timezone=timezone)
    result=normalize_csv(output.getvalue().encode(),schema,as_of=as_of,source_ref='local:user_supplied_dtrader_capture')
    result['original_source_sha256']=audit['source_sha256']
    result['capture_audit']=audit
    result['capture_audit'].update(market_identity='operator_confirmed:'+symbol,timezone=timezone,
                                   bar_timestamp_semantics='operator_confirmed_bar_open')
    result['excluded_final_snapshot_rows']=audit['excluded_final_rows']
    return result
