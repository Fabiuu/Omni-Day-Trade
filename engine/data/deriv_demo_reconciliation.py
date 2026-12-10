"""Strict parsers for host new-API response shapes. No transport or writes.

Typed results preserve TIE/unknown explicitly. They do not authenticate account
ownership or authorize trading. Caller must bind the verified session itself.
"""
from dataclasses import dataclass,field
from decimal import Decimal,localcontext
import json
import re
from engine.data import deriv_demo_common as c


@dataclass(frozen=True)
class DemoBuyReceipt:
    contract_id: int=field(repr=False)
    account_ref: str=field(repr=False)
    request_id: int
    buy_price: Decimal=Decimal(1)
    # issue 70 (criterio do dono): na adocao pos-recibo-perdido o recibo
    # grava o buy_price REAL do portfolio e o ask da proposta fica AQUI,
    # em campo separado, para auditoria. None no recibo do fluxo normal.
    # compare=False: a chegada tardia do recibo real (parse, sem ask) nao
    # pode virar conflito falso contra o recibo adotado.
    proposal_ask: Decimal=field(default=None,compare=False)


@dataclass(frozen=True)
class DemoSettlementEvidence:
    contract_id: int=field(repr=False)
    transaction_id: int=field(repr=False)
    account_ref: str=field(repr=False)
    buy_price: Decimal
    sell_price: Decimal
    profit: Decimal
    purchase_time: int
    sell_time: int
    status: str
    # v22x30 (decisão registrada): fonte passou a ser parametro (POC como
    # fonte principal do settlement); default preserva os 9 argumentos
    # posicionais de sempre.
    source: str='Deriv_profit_table'


def _integer(value,name):
    if type(value) is not int or not 0<value<=2**53:raise ValueError('invalid_'+name)
    return value


def _account(value):
    if type(value) is not str or re.fullmatch(r'dot-[0-9a-f]{32}',value) is None:
        raise ValueError('verified_demo_account_ref_required')


def _amount(value):
    if type(value) not in (int,float,str,Decimal) or len(str(value))>128:
        raise ValueError('invalid_amount')
    result=c.number(value)
    if result.copy_abs()>10**9:raise ValueError('amount_bound')
    return result


def _stake(stake):
    """v22x37zg: stake da operacao (default 1 = legado byte-identico).
    Positivo, finito, ate 6 inteiros e 2 decimais."""
    if stake is None:return Decimal(1)
    if type(stake) is bool or type(stake) not in (int,float,str,Decimal):raise ValueError('invalid_stake')
    text=repr(stake) if type(stake) is float else str(stake)
    if re.fullmatch(r'[0-9]{1,6}(\.[0-9]{1,2})?',text) is None:raise ValueError('invalid_stake')
    value=Decimal(text)
    if not 0<value:raise ValueError('invalid_stake')
    return value


def _envelope(raw,request,kind):
    if type(raw) not in (bytes,str) or len(raw)>262144:raise ValueError('response_size')
    def nonfinite(_):raise ValueError('nonfinite_response')
    obj=json.loads(raw,object_pairs_hook=c.pairs,parse_constant=nonfinite)
    if type(obj) is not dict or 'error' in obj or 'errors' in obj:
        raise ValueError('response_unavailable')
    if (type(obj.get('req_id')) is not int or obj['req_id']!=request['req_id']
            or obj.get('msg_type')!=kind or 'echo_req' in obj and obj['echo_req']!=request
            or type(obj.get(kind)) is not dict):
        raise ValueError('response_correlation')
    return obj[kind]


def parse_demo_buy_receipt(raw,*,request_id,proposal_id,account_ref,stake=None):
    stake=_stake(stake)
    _integer(request_id,'request_id');_account(account_ref)
    if type(proposal_id) is not str or re.fullmatch(r'[A-Za-z0-9_-]{1,128}',proposal_id) is None:
        raise ValueError('invalid_proposal_id')
    result=_envelope(raw,dict(buy=proposal_id,price=1 if stake==1 else float(stake),req_id=request_id),'buy')
    cid=_integer(result.get('contract_id'),'contract_id')
    if _amount(result.get('buy_price'))!=stake:raise ValueError('fixed_stake_receipt_mismatch')
    return DemoBuyReceipt(cid,account_ref,request_id,stake)


def parse_demo_profit_table(raw,*,request_id,contract_id,account_ref,reserved_ms,observed_ms,stake=None):
    """Returns explicit pending/manual-review status, NEVER no-buy evidence.

    Exact contract only. Window+price are NOT used to guess an unknown contract.
    Duplicate/page overflow/conflict fail closed, even if a different row fits.
    """
    for value,name in ((request_id,'request_id'),(contract_id,'contract_id'),
            (reserved_ms,'reserved_ms'),(observed_ms,'observed_ms')):_integer(value,name)
    _account(account_ref);stake=_stake(stake)
    elapsed=observed_ms-reserved_ms
    if elapsed<900000:raise ValueError('settlement_not_due')
    request=dict(profit_table=1,date_from=reserved_ms//1000-60,limit=500,offset=0,sort='DESC',req_id=request_id)
    table=_envelope(raw,request,'profit_table')
    rows=table.get('transactions');count=table.get('count')
    if (type(rows) is not list or len(rows)>500 or any(type(r) is not dict for r in rows)
            or type(count) is not int or not len(rows)<=count<=2**53):
        raise ValueError('profit_table_shape')
    found=[r for r in rows if type(r.get('contract_id')) is int and r['contract_id']==contract_id]
    if len(found)>1:raise ValueError('profit_duplicate')
    if not found:
        if count>500:raise ValueError('profit_page_overflow_manual_review')
        return dict(status='manual_review_missing_settlement' if elapsed>=1200000 else 'pending_settlement',
            no_buy_proven=False,retry_buy=False)
    row=found[0];buy=_amount(row.get('buy_price'));sell=_amount(row.get('sell_price'))
    purchase=_integer(row.get('purchase_time'),'purchase_time')
    sold=_integer(row.get('sell_time'),'sell_time')
    tx=_integer(row.get('transaction_id'),'transaction_id')
    if buy!=stake or sell<0:raise ValueError('profit_fixed_stake_fields')
    if not (reserved_ms-10000<=purchase*1000<=reserved_ms+30000
            and purchase+890<=sold and sold*1000<=observed_ms+10000):
        raise ValueError('profit_timing')
    with localcontext() as ctx:
        ctx.prec=400;profit=sell-buy
    if profit < -stake:raise ValueError('profit_bound')
    return DemoSettlementEvidence(contract_id,tx,account_ref,buy,sell,profit,purchase,sold,
        'WIN' if profit>0 else 'LOSS' if profit<0 else 'TIE')


def parse_demo_poc_settlement(raw,*,request_id,contract_id,account_ref,reserved_ms,observed_ms,stake=None):
    """v22x30 (decisão registrada): settlement pela proposal_open_contract
    (fonte PRINCIPAL do loop; profit_table virou fallback). Mesma
    disciplina do parse_demo_profit_table: contrato exato, envelope
    correlacionado, campos estritos, NUNCA adivinhar por janela/preco.
    is_sold=0 = pendente; pendente esgotado = manual_review; status e
    is_sold contam a MESMA historia ou falha fechado."""
    for value,name in ((request_id,'request_id'),(contract_id,'contract_id'),
            (reserved_ms,'reserved_ms'),(observed_ms,'observed_ms')):_integer(value,name)
    _account(account_ref);stake=_stake(stake)
    elapsed=observed_ms-reserved_ms
    if elapsed<900000:raise ValueError('settlement_not_due')
    request=dict(proposal_open_contract=1,contract_id=contract_id,req_id=request_id)
    poc=_envelope(raw,request,'proposal_open_contract')
    if type(poc.get('contract_id')) is not int or isinstance(poc.get('contract_id'),bool) \
            or poc['contract_id']!=contract_id:
        raise ValueError('poc_wrong_contract')
    sold=poc.get('is_sold');status=poc.get('status')
    if type(sold) is not int or sold not in (0,1) \
            or type(status) is not str:
        raise ValueError('poc_sold_shape')
    if sold==0:
        if status!='open':raise ValueError('poc_status_conflict')
        return dict(status='manual_review_missing_settlement' if elapsed>=1200000 else 'pending_settlement',
            no_buy_proven=False,retry_buy=False)
    if status not in ('won','lost','sold'):raise ValueError('poc_status_conflict')
    buy=_amount(poc.get('buy_price'));sell=_amount(poc.get('sell_price'))
    purchase=_integer(poc.get('purchase_time'),'purchase_time')
    sold_t=_integer(poc.get('sell_time'),'sell_time')
    txids=poc.get('transaction_ids')
    if type(txids) is not dict:raise ValueError('poc_transaction_ids')
    tx=_integer(txids.get('sell'),'transaction_id')
    if buy!=stake or sell<0:raise ValueError('profit_fixed_stake_fields')
    if not (reserved_ms-10000<=purchase*1000<=reserved_ms+30000
            and purchase+890<=sold_t and sold_t*1000<=observed_ms+10000):
        raise ValueError('profit_timing')
    with localcontext() as ctx:
        ctx.prec=400;profit=sell-buy
    if profit<-stake:raise ValueError('profit_bound')
    result='WIN' if profit>0 else 'LOSS' if profit<0 else 'TIE'
    # status do broker e lucro calculado NUNCA divergem (sold = venda
    # antecipada, sinal livre).
    if status=='won' and result!='WIN' or status=='lost' and result!='LOSS':
        raise ValueError('poc_status_profit_conflict')
    return DemoSettlementEvidence(contract_id,tx,account_ref,buy,sell,profit,purchase,sold_t,
        result,source='Deriv_proposal_open_contract')


# Prova de NAO-compra (opt-in ODT_RECONCILIA_UNKNOWN=1; decisão registrada). So
# leitura: usa respostas ja obtidas de {'portfolio':1} e {'profit_table':1}.
# Prova = as DUAS leituras bem formadas, correlacionadas, sem paginacao
# estourada, feitas depois do prazo, sem NENHUM contrato candidato na janela
# da reserva. Qualquer duvida = manual_review (nunca chute por preco/janela).
def achado_unico_na_janela(portfolio_raw,*,portfolio_request_id,reserved_ms,observed_ms,
                           symbol,contract_type,expected_price,known_contract_ids=()):
    """Espelho de prova_sem_compra para o caso ACHADO (issue 70, criterio do
    dono): o recibo do buy se perdeu (race da borda) e o portfolio
    read-only responde se a Deriv comprou. 'achado' SOMENTE com EXATAMENTE 1
    contrato aberto casando os QUATRO criterios (nunca adotar contrato
    aberto a mao ou de outro ciclo): symbol exato (linha sem symbol legivel
    NUNCA e candidata), contract_type exato, buy_price == expected_price
    (stake; o ask da proposta) e purchase_time na janela
    [reserved_ms-10s, observed_ms+30s], contract_id fora de
    known_contract_ids. 0 candidatos = 'nao_achado'; 2+, candidato com
    preco ilegivel ou QUASE-candidato (mesmo simbolo e janela, tipo ou
    stake divergente/ilegivel) = 'ambiguidade' (nunca parecer vazio limpo);
    desvio de forma = 'resposta_invalida'. profit_table NAO entra: sem
    campo de simbolo, nao amarra o contrato a ESTA intent."""
    import hashlib
    def falha(motivo,**extra):
        return dict(status=motivo,no_buy_proven=False,retry_buy=False,**extra)
    if type(symbol) is not str or not symbol:
        raise ValueError('invalid_symbol')
    if type(contract_type) is not str or not contract_type:
        raise ValueError('invalid_contract_type')
    if (type(expected_price) is not Decimal or not expected_price.is_finite()
            or expected_price<=0):
        raise ValueError('invalid_expected_price')
    known=frozenset(known_contract_ids or ())
    lo,hi=(reserved_ms-10000)//1000,(observed_ms+30000)//1000
    try:
        carteira=_envelope(portfolio_raw,dict(portfolio=1,req_id=portfolio_request_id),'portfolio')
    except (ValueError,TypeError):
        return falha('resposta_invalida')
    abertos=carteira.get('contracts')
    if type(abertos) is not list or any(type(r) is not dict for r in abertos):
        return falha('resposta_invalida')
    ev=dict(reserved_ms=reserved_ms,observed_ms=observed_ms,janela_s=[lo,hi],symbol=symbol,
        contract_type=contract_type,expected_price=str(expected_price),
        portfolio_contratos=len(abertos),
        portfolio_sha256=hashlib.sha256(portfolio_raw if type(portfolio_raw) is bytes else portfolio_raw.encode()).hexdigest())
    cands=[]
    ilegivel=False
    quase=False
    for r in abertos:
        if r.get('symbol')!=symbol:continue
        cid=r.get('contract_id')
        if type(cid) is not int or isinstance(cid,bool) or cid in known:continue
        pt=r.get('purchase_time')
        if type(pt) is not int or isinstance(pt,bool) or not lo<=pt<=hi:continue
        try:
            bp=_amount(r.get('buy_price'))
        except (ValueError,TypeError,c.Stop):
            ilegivel=True;continue
        if bp is None:
            ilegivel=True;continue
        # Mesmo simbolo e janela, mas tipo ou stake divergente/ilegivel:
        # contrato aberto a mao ou de outro ciclo - NUNCA candidato e o
        # resultado NUNCA pode parecer 'vazio limpo' (ambiguidade).
        ct=r.get('contract_type')
        if type(ct) is not str or ct!=contract_type or bp!=expected_price:
            quase=True;continue
        cands.append((cid,bp,pt))
    if ilegivel or quase or len(cands)>1:return falha('ambiguidade',evidence=ev)
    if not cands:return falha('nao_achado',evidence=ev)
    cid,bp,pt=cands[0]
    return dict(status='achado',no_buy_proven=False,retry_buy=False,
        contract_id=cid,buy_price=bp,purchase_time=pt,evidence=ev)


def prova_sem_compra(portfolio_raw,profit_raw,*,portfolio_request_id,profit_request_id,
                     reserved_ms,observed_ms,known_contract_ids=()):
    import hashlib
    for value,name in ((portfolio_request_id,'portfolio_request_id'),(profit_request_id,'profit_request_id'),
            (reserved_ms,'reserved_ms'),(observed_ms,'observed_ms')):_integer(value,name)
    known={x for x in known_contract_ids if type(x) is int}
    def manual(motivo,**extra):
        return dict(status='manual_review',no_buy_proven=False,retry_buy=False,motivo=motivo,**extra)
    if observed_ms-reserved_ms<900000:return manual('leitura_antes_do_prazo')
    lo,hi=reserved_ms-10000,reserved_ms+30000
    try:
        carteira=_envelope(portfolio_raw,dict(portfolio=1,req_id=portfolio_request_id),'portfolio')
        tabela=_envelope(profit_raw,dict(profit_table=1,date_from=reserved_ms//1000-60,limit=500,
            offset=0,sort='DESC',req_id=profit_request_id),'profit_table')
    except (ValueError,TypeError):
        return manual('resposta_invalida_ou_indisponivel')
    abertos=carteira.get('contracts')
    linhas=tabela.get('transactions');total=tabela.get('count')
    if type(abertos) is not list or any(type(r) is not dict for r in abertos):return manual('portfolio_shape')
    if (type(linhas) is not list or any(type(r) is not dict for r in linhas)
            or type(total) is not int or total<len(linhas) or total>500 or len(linhas)>500):
        return manual('profit_table_shape_ou_paginacao')
    def candidato(r,campos):
        cid=r.get('contract_id')
        if type(cid) is int and cid in known:return False
        for campo in campos:
            t=r.get(campo)
            if type(t) is int and not isinstance(t,bool):return lo<=t*1000<=hi
        return True  # sem horario legivel: nao da para excluir
    n_ab=sum(1 for r in abertos if candidato(r,('purchase_time','date_start')))
    n_pt=sum(1 for r in linhas if candidato(r,('purchase_time',)))
    ev=dict(reserved_ms=reserved_ms,observed_ms=observed_ms,janela_ms=[lo,hi],
        portfolio_contratos=len(abertos),profit_table_linhas=len(linhas),profit_table_count=total,
        candidatos_portfolio=n_ab,candidatos_profit_table=n_pt,
        portfolio_sha256=hashlib.sha256(portfolio_raw if type(portfolio_raw) is bytes else portfolio_raw.encode()).hexdigest(),
        profit_table_sha256=hashlib.sha256(profit_raw if type(profit_raw) is bytes else profit_raw.encode()).hexdigest())
    if n_ab or n_pt:return manual('contrato_candidato_na_janela',evidence=ev)
    return dict(status='no_buy_proven',no_buy_proven=True,retry_buy=False,motivo='sem_contrato_nas_duas_leituras',evidence=ev)


def analisa_boot_pendente(portfolio_raw,profit_raw,*,portfolio_request_id,profit_request_id,
                          reserved_ms,observed_ms):
    """Boot-reconcile (ordem do dono 14:24:37): analisa as leituras READ-ONLY
    (portfolio + profit_table) para uma linha 'intent' pendente
    (contract_id NULL — crash no meio do slot ou chave legada ':decision:'
    da migracao 1.0.0->1.1.0). Mesma disciplina da prova_sem_compra:
    envelopes correlacionados, shapes estritos, janela
    [reserved-10s, reserved+30s], prazo minimo de 15 min, NUNCA adivinhar
    entre varios candidatos. 0 candidatos nas duas leituras ->
    'boot_sem_contrato'; EXATAMENTE 1 candidato, na profit_table, com os
    campos estritos de venda -> 'boot_settled' com o contract_id da prova;
    qualquer outra forma -> 'manual_review' (fail-closed)."""
    import hashlib
    for value,name in ((portfolio_request_id,'portfolio_request_id'),(profit_request_id,'profit_request_id'),
            (reserved_ms,'reserved_ms'),(observed_ms,'observed_ms')):_integer(value,name)
    def manual(motivo,**extra):
        return dict(status='manual_review',no_buy_proven=False,retry_buy=False,motivo=motivo,**extra)
    if observed_ms-reserved_ms<900000:return manual('leitura_antes_do_prazo')
    lo,hi=reserved_ms-10000,reserved_ms+30000
    try:
        carteira=_envelope(portfolio_raw,dict(portfolio=1,req_id=portfolio_request_id),'portfolio')
        tabela=_envelope(profit_raw,dict(profit_table=1,date_from=reserved_ms//1000-60,limit=500,
            offset=0,sort='DESC',req_id=profit_request_id),'profit_table')
    except (ValueError,TypeError):
        return manual('resposta_invalida_ou_indisponivel')
    abertos=carteira.get('contracts')
    linhas=tabela.get('transactions');total=tabela.get('count')
    if type(abertos) is not list or any(type(r) is not dict for r in abertos):return manual('portfolio_shape')
    if (type(linhas) is not list or any(type(r) is not dict for r in linhas)
            or type(total) is not int or total<len(linhas) or total>500 or len(linhas)>500):
        return manual('profit_table_shape_ou_paginacao')
    def na_janela(r,campos):
        for campo in campos:
            t=r.get(campo)
            if type(t) is int and not isinstance(t,bool):return lo<=t*1000<=hi
        return True  # sem horario legivel: nao da para excluir
    cand_ab=[r for r in abertos if na_janela(r,('purchase_time','date_start'))]
    cand_pt=[r for r in linhas if na_janela(r,('purchase_time',))]
    ev=dict(reserved_ms=reserved_ms,observed_ms=observed_ms,janela_ms=[lo,hi],
        portfolio_contratos=len(abertos),profit_table_linhas=len(linhas),profit_table_count=total,
        candidatos_portfolio=len(cand_ab),candidatos_profit_table=len(cand_pt),
        portfolio_sha256=hashlib.sha256(portfolio_raw if type(portfolio_raw) is bytes else portfolio_raw.encode()).hexdigest(),
        profit_table_sha256=hashlib.sha256(profit_raw if type(profit_raw) is bytes else profit_raw.encode()).hexdigest())
    if len(cand_ab)+len(cand_pt)>1:return manual('candidato_ambiguo_na_janela',evidence=ev)
    if cand_ab:return manual('contrato_aberto_na_janela',evidence=ev)
    if not cand_pt:return dict(status='boot_sem_contrato',motivo='boot_sem_contrato_nas_duas_leituras',
        retry_buy=False,evidence=ev)
    r=cand_pt[0]
    try:
        cid=_integer(r.get('contract_id'),'contract_id')
        tx=_integer(r.get('transaction_id'),'transaction_id')
        buy=_amount(r.get('buy_price'));sell=_amount(r.get('sell_price'))
        purchase=_integer(r.get('purchase_time'),'purchase_time')
        sold=_integer(r.get('sell_time'),'sell_time')
    except (ValueError,TypeError):
        return manual('candidato_sem_campos_estritos',evidence=ev)
    if sell<0 or not (purchase+890<=sold and sold*1000<=observed_ms+10000):
        return manual('candidato_timing_invalido',evidence=ev)
    with localcontext() as ctx:
        ctx.prec=400;profit=sell-buy
    ev['contract_id']=cid
    return dict(status='boot_settled',motivo='boot_contrato_liquidado',retry_buy=False,
        contract_id=cid,transaction_id=tx,profit=profit,buy_price=buy,sell_price=sell,
        purchase_time=purchase,sell_time=sold,
        result='WIN' if profit>0 else 'LOSS' if profit<0 else 'TIE',evidence=ev)
