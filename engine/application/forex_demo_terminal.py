"""Explicit atomic DEMO terminal application, no network or auto-retry.

Caller must bind raw response to its verified dedicated session. Parser checks
correlation and exact CID, not server/account authenticity. No orders row is
fabricated. Durable outbox retains canonical terminal data for later memory/JSON
publication; those projections are NOT acknowledged by this function.
"""
from dataclasses import asdict
from decimal import Decimal
import hashlib,json
from engine.execution.executor import _tx
from engine.application.forex_demo_dispatch_ledger import _durable,_context,_row,_expected,ReservedDemoIntent,_account_ref,stake_kw
from engine.data.deriv_demo_reconciliation import parse_demo_profit_table,DemoSettlementEvidence
from engine.risk.forex_settlement import observe_forex_settlement_in_tx


DDL='''CREATE TABLE IF NOT EXISTS forex_demo_terminal_outbox (
    intent_key TEXT PRIMARY KEY, contract_id INTEGER NOT NULL UNIQUE,
    settlement_digest TEXT NOT NULL, payload TEXT NOT NULL,
    settled_at INTEGER)'''


# ACK duravel do espelho JSON por operacao (dono): a linha so existe se a
# linha da outbox existe (trigger) e a linha da outbox com ACK nao pode ser
# apagada (trigger). Sem ACK = pendente; o drain reescreve o espelho e registra.
ACK_DDL=('''CREATE TABLE IF NOT EXISTS forex_demo_json_ack (
    intent_key TEXT PRIMARY KEY, settlement_digest TEXT NOT NULL,
    operation_id TEXT NOT NULL UNIQUE, record_digest TEXT NOT NULL)''',
 '''CREATE TRIGGER IF NOT EXISTS forex_demo_json_ack_exige_outbox BEFORE INSERT ON forex_demo_json_ack
    WHEN NOT EXISTS (SELECT 1 FROM forex_demo_terminal_outbox o WHERE o.intent_key=NEW.intent_key
                     AND o.settlement_digest=NEW.settlement_digest)
    BEGIN SELECT RAISE(ABORT,'ack_sem_linha_da_outbox'); END''',
 '''CREATE TRIGGER IF NOT EXISTS forex_demo_outbox_nao_apaga_com_ack BEFORE DELETE ON forex_demo_terminal_outbox
    WHEN EXISTS (SELECT 1 FROM forex_demo_json_ack a WHERE a.intent_key=OLD.intent_key)
    BEGIN SELECT RAISE(ABORT,'outbox_com_ack_nao_apaga'); END''',
 '''CREATE TRIGGER IF NOT EXISTS forex_demo_json_ack_imutavel BEFORE UPDATE ON forex_demo_json_ack
    BEGIN SELECT RAISE(ABORT,'ack_imutavel'); END''')
ACK_ATENCAO_S=300.0    # pendente ha mais de 5 min = ATENCAO
ACK_FALHA_S=1800.0     # pendente ha mais de 30 min = FALHA


def install_demo_terminal_outbox(conn):
    _durable(conn)
    with _tx(conn):
        conn.execute(DDL)
        # Item 343: bancos antigos (ex.: o omni.db do PC) tem a outbox de
        # 4 colunas. ADD COLUMN idempotente; linhas antigas ficam com
        # settled_at NULL e NUNCA sao preenchidas com hora de fechamento,
        # replay ou migracao — a chegada verificavel nao existe para elas.
        cols={r[1] for r in conn.execute('PRAGMA table_info(forex_demo_terminal_outbox)')}
        if 'settled_at' not in cols:
            conn.execute('ALTER TABLE forex_demo_terminal_outbox ADD COLUMN settled_at INTEGER')
        for stmt in ACK_DDL:conn.execute(stmt)


def desfaz_settled_at_outbox(conn):
    """Reversa da migracao do item 343 (ordem do dono): a outbox volta ao
    schema de 4 colunas. Fail-closed: SOMENTE sem nenhuma chegada gravada
    (todo settled_at NULL — historico verificavel NUNCA se apaga) e sem
    nenhum ACK (projecao reconhecida). Atomica: um unico _tx — qualquer
    falha faz ROLLBACK e o banco fica exatamente como estava. Idempotente:
    schema ja em 4 colunas = no-op (False)."""
    _durable(conn)
    with _tx(conn):
        cols = {r[1] for r in conn.execute(
            'PRAGMA table_info(forex_demo_terminal_outbox)')}
        if 'settled_at' not in cols:
            return False
        n = conn.execute(
            'SELECT count(*) FROM forex_demo_terminal_outbox'
            ' WHERE settled_at IS NOT NULL').fetchone()[0]
        if n:
            raise ValueError('reversa_impossivel_com_chegadas')
        n = conn.execute(
            'SELECT count(*) FROM forex_demo_json_ack').fetchone()[0]
        if n:
            raise ValueError('reversa_impossivel_com_ack')
        conn.execute(
            'CREATE TABLE forex_demo_terminal_outbox_pre343 ('
            'intent_key TEXT PRIMARY KEY, contract_id INTEGER NOT NULL UNIQUE,'
            ' settlement_digest TEXT NOT NULL, payload TEXT NOT NULL)')
        # triggers que referenciam a outbox sao derrubados antes da cirurgia
        # e recriados depois pelo MESMO DDL oficial (byte-identico)
        conn.execute('DROP TRIGGER IF EXISTS forex_demo_json_ack_exige_outbox')
        conn.execute(
            'INSERT INTO forex_demo_terminal_outbox_pre343'
            ' SELECT intent_key, contract_id, settlement_digest, payload'
            ' FROM forex_demo_terminal_outbox')
        conn.execute('DROP TABLE forex_demo_terminal_outbox')
        conn.execute(
            'ALTER TABLE forex_demo_terminal_outbox_pre343'
            ' RENAME TO forex_demo_terminal_outbox')
        for stmt in ACK_DDL[1:]:
            conn.execute(stmt)
        return True


def _record_digest(record):
    return hashlib.sha256(json.dumps(record,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def registra_ack_espelho(conn,intent_key,record):
    """Registra o ACK do espelho JSON (ja gravado e relido pelo chamador) numa
    transacao unica, SO se a linha da outbox existe e o id e op:<contract_id>.
    Idempotente: o mesmo ACK devolve 'ja_registrado'; digest diferente para o
    mesmo intent e erro (nunca sobrescreve)."""
    _durable(conn)
    if type(intent_key) is not str or type(record) is not dict:raise ValueError('ack_argumentos')
    rd=_record_digest(record)
    with _tx(conn):
        out=conn.execute('SELECT contract_id,settlement_digest FROM forex_demo_terminal_outbox WHERE intent_key=?',(intent_key,)).fetchone()
        if out is None:raise ValueError('ack_sem_linha_da_outbox')
        if record.get('operation_id')!='op:'+str(out[0]):raise ValueError('ack_operation_id_divergente')
        prev=conn.execute('SELECT settlement_digest,operation_id,record_digest FROM forex_demo_json_ack WHERE intent_key=?',(intent_key,)).fetchone()
        if prev is not None:
            if prev!=(out[1],record['operation_id'],rd):raise ValueError('terminal_json_ack_conflict')
            return 'ja_registrado'
        conn.execute('INSERT INTO forex_demo_json_ack VALUES(?,?,?,?)',(intent_key,out[1],record['operation_id'],rd))
    return 'registrado'


def ack_pendentes(conn,limit=50):
    """Linhas da outbox SEM ACK, mais antigas primeiro: (intent_key,
    contract_id, settle_epoch, payload)."""
    _durable(conn)
    return conn.execute('SELECT o.intent_key,o.contract_id,i.settle_epoch,o.payload FROM forex_demo_terminal_outbox o'
        ' LEFT JOIN forex_demo_json_ack a ON a.intent_key=o.intent_key'
        ' LEFT JOIN order_intents i ON i.idempotency_key=o.intent_key'
        ' WHERE a.intent_key IS NULL ORDER BY i.settle_epoch,o.contract_id LIMIT ?',(int(limit),)).fetchall()


def ack_estado(conn,agora):
    """{'pendentes': n, 'desde': epoch do mais antigo pendente ou None,
    'estado': 'OK'|'ATENCAO'|'FALHA'}: >5 min ATENCAO, >30 min FALHA."""
    rows=ack_pendentes(conn,limit=1000)
    if not rows:return dict(pendentes=0,desde=None,estado='OK')
    ts=[r[2] for r in rows if type(r[2]) is int]
    desde=min(ts) if ts else None
    idade=0.0 if desde is None else max(0.0,float(agora)-desde)
    est='FALHA' if idade>ACK_FALHA_S else ('ATENCAO' if idade>ACK_ATENCAO_S else 'OK')
    return dict(pendentes=len(rows),desde=desde,estado=est)


def reconcilia_acks(conn,*,carrega,salva,conta='DEMO',code_hash='0'*40,provenance='demo_verified',limit=50):
    """Drain do ACK: para cada linha da outbox sem ACK, usa o espelho ja gravado
    (carrega(operation_id) -> dict|None) ou, se faltar, reescreve a partir da
    outbox (salva(record)), e so entao registra o ACK. Espelho que falha
    continua pendente (a proxima chamada tenta de novo). Devolve contagens."""
    feito=pend=0
    for key,cid,epoch,payload in ack_pendentes(conn,limit):
        opid='op:'+str(cid)
        try:
            data=json.loads(payload);st=data['settlement']
            digest=conn.execute('SELECT settlement_digest FROM forex_demo_terminal_outbox WHERE intent_key=?',(key,)).fetchone()[0]
            # outbox e ledger precisam concordar (sem adulteracao) antes de qualquer espelho/ACK
            if hashlib.sha256(json.dumps(st,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()!=digest or data['settlement_digest']!=digest:
                raise ValueError('terminal_json_digest_changed')
            led=conn.execute('SELECT state,contract_id,settle_profit,settle_digest,created_ms FROM order_intents WHERE idempotency_key=?',(key,)).fetchone()
            profit=Decimal(st['profit'])
            if led is None or led[0]!='settled' or led[1]!=cid or led[3]!=digest or Decimal(led[2])!=profit:
                raise ValueError('terminal_json_binding_changed')
            resultado={'WIN':'win','LOSS':'loss','TIE':'neutral'}[st['status']]
            rec=carrega(opid)
            if rec is None:
                rec=dict(schema_version=1,operation_id=opid,conta=conta,symbol=data['symbol'],direction=data['direction'],
                    decided_at=led[4]//1000,result=resultado,profit=float(profit),confidence=None,
                    provenance=provenance,code_hash=code_hash)
                salva(rec)
                rec=carrega(opid)
                if rec is None:raise ValueError('espelho_nao_confirmado')
            # espelho ja existente precisa bater com a outbox (arquivo adulterado nunca recebe ACK)
            if (rec.get('operation_id'),rec.get('conta'),rec.get('symbol'),rec.get('direction'),rec.get('result'),Decimal(str(rec.get('profit'))))!=(opid,conta,data['symbol'],data['direction'],resultado,profit):
                raise ValueError('espelho_diverge_da_outbox')
            registra_ack_espelho(conn,key,rec)
            feito+=1
        except Exception:
            pend+=1
    return dict(registrados=feito,pendentes=pend)


def apply_demo_profit_table(*,enabled=False,conn=None,binding=None,context=None,risk=None,raw=None,
        request_id=None,observed_ms=None,session_guard=None,extra_symbols=None,
        forex_symbols=None,parser=parse_demo_profit_table):
    if type(enabled) is not bool:raise ValueError('strict_settlement_flag_required')
    if not enabled:return dict(status='disabled',execution_allowed=False,purchase_allowed=False)
    _durable(conn)
    if type(binding) is not ReservedDemoIntent or not callable(session_guard):raise ValueError('exact_terminal_binding_required')
    if session_guard(_account_ref(binding.scope)) is not True:raise ValueError('terminal_verified_session_required')
    old=_row(conn,binding.key)
    if old is None or old[5] not in ('bought_unrecorded','settled') or old[6] is None:
        raise ValueError('terminal_known_contract_required')
    cid=old[6]
    # v22x30 (decisão registrada): parser da fonte e parametro (POC
    # principal, profit_table fallback); default inalterado.
    evidence=parser(raw,request_id=request_id,contract_id=cid,
        account_ref=_account_ref(binding.scope),reserved_ms=binding.created_ms,observed_ms=observed_ms,
        **stake_kw(conn,cid))
    if type(evidence) is not DemoSettlementEvidence:
        return dict(evidence,execution_allowed=False,purchase_allowed=False)
    fields=asdict(evidence)
    for key in ('buy_price','sell_price','profit'):fields[key]=format(fields[key].normalize(),'f')
    canonical=json.dumps(fields,sort_keys=True,separators=(',',':'),allow_nan=False)
    digest=hashlib.sha256(canonical.encode()).hexdigest()
    status={'WIN':'won','LOSS':'lost','TIE':'tie'}[evidence.status]
    profit=format(evidence.profit.normalize(),'f')
    payload=json.dumps(dict(environment='demo',intent_key=binding.key,decision_id=binding.decision_row[0],
        signal_id=binding.decision_row[1],symbol=binding.symbol,direction=binding.decision_row[4],
        settlement=fields,settlement_digest=digest,memory_json_acknowledged=False,
        execution_allowed=False,purchase_allowed=False),sort_keys=True,separators=(',',':'),allow_nan=False)
    with _tx(conn):
        scopes=_context(conn,context)
        if scopes.get(binding.symbol)!=binding.scope:raise ValueError('terminal_account_pair_mismatch')
        if session_guard(_account_ref(binding.scope)) is not True:raise ValueError('terminal_session_changed')
        actual=_row(conn,binding.key)
        terminal=conn.execute('SELECT settle_profit,settle_status,settle_epoch,settle_digest FROM order_intents WHERE idempotency_key=?',(binding.key,)).fetchone()
        published=conn.execute('SELECT contract_id,settlement_digest,payload,settled_at FROM forex_demo_terminal_outbox WHERE intent_key=?',(binding.key,)).fetchone()
        expected=(profit,status,evidence.sell_time,digest)
        replay=actual==_expected(binding,'settled',cid,stake_usd=risk.forex_cfg.stake_usd)
        if replay:
            if tuple(terminal)!=expected or published[:3]!=(cid,digest,payload):raise ValueError('terminal_replay_conflict')
        else:
            if actual!=_expected(binding,'bought_unrecorded',cid,stake_usd=risk.forex_cfg.stake_usd) or tuple(terminal)!=(None,None,None,None) or published is not None:
                raise ValueError('terminal_transition_conflict')
            conn.execute("UPDATE order_intents SET state='settled',settle_profit=?,settle_status=?,settle_epoch=?,settle_digest=? WHERE idempotency_key=?",(*expected,binding.key))
            observe_forex_settlement_in_tx(conn,risk,control_session_id=context.control_session_id,
                pair_scopes=scopes,session_start_ms=context.session_start_ms,day_start_ms=observed_ms//86400000*86400000,
                symbol=binding.symbol,idempotency_key=binding.key,contract_id=cid,digest=digest,observed_ms=observed_ms,
                extra_symbols=extra_symbols,forex_symbols=forex_symbols)
            # Item 343: settled_at = chegada UTC (observed_ms) da PRIMEIRA
            # persistencia valida; replays nunca regravam (sem UPDATE).
            if type(observed_ms) is not int or observed_ms<=0:raise ValueError('terminal_observed_ms_invalido')
            conn.execute('INSERT INTO forex_demo_terminal_outbox (intent_key,contract_id,settlement_digest,payload,settled_at) VALUES(?,?,?,?,?)',(binding.key,cid,digest,payload,observed_ms))
        if _row(conn,binding.key)!=_expected(binding,'settled',cid,stake_usd=risk.forex_cfg.stake_usd):raise ValueError('terminal_readback_failed')
    if conn.execute('PRAGMA quick_check').fetchall()!=[('ok',)]:raise ValueError('terminal_durability_unconfirmed')
    return dict(status='terminal_applied_outbox_pending',result=evidence.status,profit=profit,
        replay=replay,settled_at=published[3] if replay else observed_ms,
        memory_json_acknowledged=False,execution_allowed=False,purchase_allowed=False)
