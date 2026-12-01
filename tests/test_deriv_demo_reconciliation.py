import json
from decimal import Decimal
import pytest
from engine.data.deriv_demo_reconciliation import parse_demo_buy_receipt,parse_demo_profit_table,DemoSettlementEvidence

REF='dot-'+'a'*32
RESERVED=1800000000000
NOW=RESERVED+910000
CID=901


def buy(**changes):
    obj=dict(req_id=3,msg_type='buy',buy=dict(contract_id=CID,buy_price=1))
    obj.update(changes);return json.dumps(obj)


def profit(row=None,*,count=1,rows=None,**changes):
    row=row or dict(contract_id=CID,transaction_id=702,buy_price='1',sell_price='1.80',
        purchase_time=RESERVED//1000,sell_time=RESERVED//1000+900)
    obj=dict(req_id=5,msg_type='profit_table',profit_table=dict(count=count,transactions=[row] if rows is None else rows))
    obj.update(changes);return json.dumps(obj)


def parse(raw,**kw):
    args=dict(request_id=5,contract_id=CID,account_ref=REF,reserved_ms=RESERVED,observed_ms=NOW);args.update(kw)
    return parse_demo_profit_table(raw,**args)


def test_buy_receipt_requires_exact_correlation_and_fixed_stake():
    result=parse_demo_buy_receipt(buy(),request_id=3,proposal_id='fixture',account_ref=REF)
    assert result.contract_id==CID and result.buy_price==Decimal(1) and result.account_ref==REF
    assert str(CID) not in repr(result) and REF not in repr(result)


@pytest.mark.parametrize('changes',[
    dict(req_id=True),dict(req_id=4),dict(msg_type='proposal'),dict(error={}),
    dict(buy={}),dict(buy=dict(contract_id=True,buy_price=1)),
    dict(buy=dict(contract_id=0,buy_price=1)),dict(buy=dict(contract_id=CID,buy_price=True)),
    dict(buy=dict(contract_id=CID,buy_price='NaN')),dict(buy=dict(contract_id=CID,buy_price=2)),
    dict(echo_req=dict(buy='other',price=1,req_id=3))])
def test_invalid_buy_receipt_stays_unavailable(changes):
    with pytest.raises((ValueError,RuntimeError)):
        parse_demo_buy_receipt(buy(**changes),request_id=3,proposal_id='fixture',account_ref=REF)


@pytest.mark.parametrize('sale,status,expected',[('1.80','WIN','0.80'),('0','LOSS','-1'),('1','TIE','0')])
def test_win_loss_tie_preserved_as_distinct_evidence(sale,status,expected):
    obj=json.loads(profit());obj['profit_table']['transactions'][0]['sell_price']=sale
    result=parse(json.dumps(obj))
    assert type(result) is DemoSettlementEvidence and result.status==status
    assert result.profit==Decimal(expected) and result.source=='Deriv_profit_table'
    assert result.contract_id==CID and result.transaction_id==702
    assert REF not in repr(result)


@pytest.mark.parametrize('field,value',[
    ('transaction_id',True),('transaction_id',0),('purchase_time',True),('sell_time',True),
    ('buy_price',0),('buy_price',2),('buy_price',True),('sell_price',None),
    ('sell_price','NaN'),('sell_price','Infinity'),('sell_price',-1),
    ('purchase_time',RESERVED//1000-11),('purchase_time',RESERVED//1000+31),
    ('sell_time',RESERVED//1000+100),('sell_time',NOW//1000+11)])
def test_bad_settlement_fields_not_silently_zero(field,value):
    obj=json.loads(profit());obj['profit_table']['transactions'][0][field]=value
    with pytest.raises((ValueError,RuntimeError)):parse(json.dumps(obj))


def test_unknown_contract_is_never_guessed_from_price_window():
    with pytest.raises(ValueError,match='contract_id'):parse(profit(),contract_id=None)
    obj=json.loads(profit());obj['profit_table']['transactions'][0]['contract_id']=CID+1
    result=parse(json.dumps(obj));assert result['status']=='pending_settlement'
    assert not result['no_buy_proven'] and not result['retry_buy']


def test_missing_after_deadline_is_manual_review_not_no_buy():
    result=parse(profit(rows=[],count=0),observed_ms=RESERVED+1200000)
    assert result==dict(status='manual_review_missing_settlement',no_buy_proven=False,retry_buy=False)


@pytest.mark.parametrize('case',['duplicate','overflow','bad_count','boolcount','badrow','manyrows','correlation','echo','early'])
def test_table_conflicts_and_early_queries_fail_closed(case):
    obj=json.loads(profit());table=obj['profit_table'];kw={}
    if case=='duplicate':table['transactions']*=2;table['count']=2
    elif case=='overflow':table['transactions']=[];table['count']=501
    elif case=='bad_count':table['count']=0
    elif case=='boolcount':table['count']=True
    elif case=='badrow':table['transactions']=[None]
    elif case=='manyrows':table['transactions']*=501;table['count']=501
    elif case=='correlation':obj['req_id']=6
    elif case=='echo':obj['echo_req']={'profit_table':1}
    else:kw['observed_ms']=RESERVED+899999
    with pytest.raises((ValueError,RuntimeError)):parse(json.dumps(obj),**kw)


def test_duplicate_json_and_nonfinite_rejected():
    for raw in ('{"req_id":5,"req_id":5}', '{"req_id":NaN}'):
        with pytest.raises((ValueError,RuntimeError)):parse(raw)


def test_exact_echo_request_from_existing_client_shape():
    obj=json.loads(profit());obj['echo_req']=dict(profit_table=1,date_from=RESERVED//1000-60,limit=500,offset=0,sort='DESC',req_id=5)
    assert parse(json.dumps(obj)).status=='WIN'


# ---------------- v22x30 (decisão registrada): POC como fonte principal ----------------

from engine.data.deriv_demo_reconciliation import parse_demo_poc_settlement


def poc(**changes):
    obj=dict(req_id=9,msg_type='proposal_open_contract',
             proposal_open_contract=dict(contract_id=CID,status='won',is_sold=1,
                buy_price='1',sell_price='1.80',purchase_time=RESERVED//1000,
                sell_time=RESERVED//1000+900,transaction_ids=dict(buy=701,sell=702)))
    for k,v in changes.items():
        if k=='poc':obj['proposal_open_contract'].update(v)
        else:obj[k]=v
    return json.dumps(obj)


def parse_poc(raw,**kw):
    args=dict(request_id=9,contract_id=CID,account_ref=REF,reserved_ms=RESERVED,observed_ms=NOW)
    args.update(kw);return parse_demo_poc_settlement(raw,**args)


@pytest.mark.parametrize('sale,status,expected',[('1.80','WIN','0.80'),('0','LOSS','-1'),('1','TIE','0')])
def test_poc_win_loss_tie_com_fonte_propria(sale,status,expected):
    obj=json.loads(poc());obj['proposal_open_contract']['sell_price']=sale
    obj['proposal_open_contract']['status']={'WIN':'won','LOSS':'lost','TIE':'sold'}[status]
    result=parse_poc(json.dumps(obj))
    assert type(result) is DemoSettlementEvidence and result.status==status
    assert result.profit==Decimal(expected) and result.source=='Deriv_proposal_open_contract'
    assert result.contract_id==CID and result.transaction_id==702
    assert REF not in repr(result) and str(CID) not in repr(result)


def test_poc_aberto_e_pendente_e_esgotado_e_manual_review():
    aberto=poc(poc=dict(status='open',is_sold=0))
    result=parse_poc(aberto)
    assert result['status']=='pending_settlement'
    assert not result['no_buy_proven'] and not result['retry_buy']
    result=parse_poc(aberto,observed_ms=RESERVED+1200000)
    assert result['status']=='manual_review_missing_settlement'


def test_poc_antes_do_vencimento_levanta_not_due():
    with pytest.raises(ValueError,match='settlement_not_due'):
        parse_poc(poc(),observed_ms=RESERVED+899999)


@pytest.mark.parametrize('field,value',[
    ('contract_id',CID+1),('contract_id',True),('is_sold',2),('is_sold',True),
    ('status','open'),('status',7),('buy_price',2),('buy_price','NaN'),
    ('sell_price',None),('sell_price','Infinity'),('sell_price',-1),
    ('purchase_time',RESERVED//1000-11),('purchase_time',RESERVED//1000+31),
    ('sell_time',RESERVED//1000+100),('sell_time',NOW//1000+11),
    ('transaction_ids',None),('transaction_ids',dict(buy=701)),
    ('transaction_ids',dict(buy=701,sell=True))])
def test_poc_campos_ruins_fecham(field,value):
    with pytest.raises((ValueError,RuntimeError)):parse_poc(poc(poc={field:value}))


def test_poc_status_e_lucro_nunca_divergem():
    with pytest.raises(ValueError,match='poc_status_profit_conflict'):
        parse_poc(poc(poc=dict(status='won',sell_price='0')))
    with pytest.raises(ValueError,match='poc_status_profit_conflict'):
        parse_poc(poc(poc=dict(status='lost',sell_price='1.80')))


def test_poc_envelope_corrompido_fecha():
    with pytest.raises((ValueError,RuntimeError)):
        parse_poc(poc(req_id=8))
    with pytest.raises((ValueError,RuntimeError)):
        parse_poc(poc(msg_type='profit_table'))
    with pytest.raises((ValueError,RuntimeError)):
        parse_poc(poc(echo_req=dict(proposal_open_contract=1,contract_id=CID+1,req_id=9)))
