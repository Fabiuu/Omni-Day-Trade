"""Offline F16 transitions for a future DEMO dispatcher, not transport/authority.

Existing order_intents only. No retry, no automatic no-buy, no parallel ledger.
Callers must keep account, source, quote and STOP checks at actual write too.
"""
import re
from dataclasses import dataclass,field
from decimal import Decimal
from engine.execution.executor import _tx,_db_path,require_intent_schema,slot_intent_key
from engine.risk.forex_persistent_session import PersistentRiskContext,require_risk_context_in_tx
from engine.risk.forex_control import observe_net,MS_PER_DAY
from engine.risk.forex_streak import _state,_time,VALID_SYMBOLS
from engine.risk.manager import RiskManager
from engine.data.deriv_demo_reconciliation import DemoBuyReceipt


@dataclass(frozen=True)
class ReservedDemoIntent:
    key: str=field(repr=False)
    scope: str=field(repr=False)
    proposal_id: str=field(repr=False)
    symbol: str
    decision_row: tuple=field(repr=False)
    created_ms: int
    stake_usd: Decimal




def _account_ref(scope):
    # Extrai a conta de 'conta:<classe>:<simbolo>' de forma AGNOSTICA a classe
    # (Driver, revisao R_100). Fail-closed: separador desconhecido nunca vira
    # conta por engano.
    if type(scope) is not str:
        raise ValueError('invalid_scope')
    for sep in (':forex:', ':synthetic_index:'):
        head, found, tail = scope.partition(sep)
        if found and head and tail:
            return head
    raise ValueError('invalid_scope')


def _durable(conn):
    if conn.isolation_level is not None or conn.in_transaction:
        raise ValueError('isolated_autocommit_database_required')
    _db_path(conn)
    if conn.execute('PRAGMA synchronous').fetchone()[0]!=2:
        raise ValueError('full_durability_required')
    require_intent_schema(conn)


def _context(conn,ctx):
    if type(ctx) is not PersistentRiskContext:raise ValueError('persistent_risk_context_required')
    scopes=dict(ctx.pair_scopes)
    require_risk_context_in_tx(conn,ctx,pair_scopes=scopes,session_start_ms=ctx.session_start_ms,
        control_session_id=ctx.control_session_id)
    return scopes


def _decision(conn,row,*,stake_usd,extra_symbols=None,forex_symbols=None):
    if type(stake_usd) is not Decimal or not stake_usd.is_finite() or stake_usd<=0:
        raise ValueError('invalid_stake')
    if type(row) is not tuple or len(row)!=9:raise ValueError('exact_decision_required')
    # Opt-in Driver v15 (sintetico 24/7): extra_symbols ADITIVO; default None
    # mantem VALID_SYMBOLS forex exato (fail-closed).
    if not (extra_symbols is None or (type(extra_symbols) is frozenset
            and all(type(s) is str and s not in VALID_SYMBOLS for s in extra_symbols))):
        raise ValueError('invalid_extra_symbols')
    # v22x37b (fix B complemento): forex_symbols ADITIVO (frx 25).
    if not (forex_symbols is None or (type(forex_symbols) is frozenset
            and all(type(s) is str and s not in VALID_SYMBOLS
                    and re.fullmatch(r'frx[A-Za-z0-9_]{1,29}',s) is not None
                    for s in forex_symbols))):
        raise ValueError('invalid_extra_symbols')
    valid=set(VALID_SYMBOLS)|(set(extra_symbols) if type(extra_symbols) is frozenset else set())|(set(forex_symbols) if type(forex_symbols) is frozenset else set())
    actual=conn.execute('''SELECT d.id,d.signal_id,s.symbol,s.epoch,d.direction,d.payout,
        d.duration_s,d.approved,d.stake FROM decisions d JOIN signals s ON s.id=d.signal_id
        WHERE d.id=?''',(row[0],)).fetchall()
    if actual!=[row] or row[2] not in valid or row[4] not in ('CALL','PUT') or row[6]!=900 or row[7]!=1 or Decimal(str(row[8]))!=stake_usd:
        raise ValueError('decision_binding_changed')


def _row(conn,key):
    return conn.execute('''SELECT scope,decision_id,proposal_id,ask_price,created_ms,state,contract_id,order_id
        FROM order_intents WHERE idempotency_key=?''',(key,)).fetchone()


def stake_de_valor(valor):
    """Stake validado a partir de UM valor (a coluna stake da decisao), pela mesma regra do _valid_stake. Nunca assume 1."""
    from engine.application.forex_decision_quote import _valid_stake, QuotePreparationError
    try:
        stake=Decimal(str(valor))
        _valid_stake(stake)
    except (ArithmeticError,TypeError,QuotePreparationError):
        raise ValueError('invalid_stake')
    return stake


def stake_gravado(decision_row):
    """Stake gravado na decisao (coluna stake, indice 8). Nunca assume 1."""
    try:
        valor=decision_row[8]
    except (IndexError,TypeError):
        raise ValueError('invalid_stake')
    return stake_de_valor(valor)


def snapshot_reserved_demo_intent(conn,*,context,symbol,decision_row,proposal_id,now_ms,stake_usd,extra_symbols=None,forex_symbols=None):
    """Snapshot a fresh exact local reservation. Does not make it dispatchable."""
    if type(stake_usd) is not Decimal or not stake_usd.is_finite() or stake_usd<=0:
        raise ValueError('invalid_stake')
    _time(now_ms,'now_ms');_durable(conn)
    with _tx(conn):
        scopes=_context(conn,context);_decision(conn,decision_row,stake_usd=stake_usd,extra_symbols=extra_symbols,forex_symbols=forex_symbols)
        if symbol not in scopes or decision_row[2]!=symbol:raise ValueError('pair_binding_mismatch')
        scope=scopes[symbol]
        # Candle fix 1.1.0 (ordem do dono 13:35:04): a chave da intent e
        # POR SLOT (par + abertura do slot) — mesma formula da reserva
        # (risk.manager.reserve_forex_intent); a linha da decision traz
        # s.epoch em [3] e d.duration_s em [6].
        key=slot_intent_key(scope,decision_row[3],decision_row[6],decision_row[0])
        row=_row(conn,key)
        if (row is None or row[:4]!=(scope,decision_row[0],proposal_id,float(stake_usd))
                or row[5:]!=('intent',None,None) or type(row[4]) is not int
                or not 0<=now_ms-row[4]<2000):
            raise ValueError('fresh_exact_intent_required')
        return ReservedDemoIntent(key,scope,proposal_id,symbol,decision_row,row[4],stake_usd)


def stake_kw(conn,contract_id):
    """v22x37zg: kwargs de stake para os parsers de settlement. Stake 1,
    contrato legado ou tabela ausente = {} (parser no default, identico).
    Stake gravado invalido propaga erro (fail-closed: nunca cai em 1)."""
    try:
        row=conn.execute('SELECT stake FROM contract_stake WHERE contract_id=?',(contract_id,)).fetchone()
    except Exception:
        return {}
    if row is None:return {}
    value=Decimal(row[0])
    return {} if value==1 else dict(stake=value)


def _expected(binding,state='intent',cid=None,*,stake_usd):
    return (binding.scope,binding.decision_row[0],binding.proposal_id,float(stake_usd),binding.created_ms,state,cid,None)


def persist_demo_unknown(conn,*,binding,context,risk,now_ms,extra_symbols=None,forex_symbols=None):
    """Commit UNKNOWN before possible write. Never adopt/retry a prior UNKNOWN."""
    _time(now_ms,'now_ms');_durable(conn)
    if type(binding) is not ReservedDemoIntent or type(risk) is not RiskManager:
        raise ValueError('typed_reservation_and_risk_required')
    if risk.forex_cfg.stake_usd!=binding.stake_usd:
        raise ValueError('stake_binding_mismatch')
    reason=None
    with _tx(conn):
        scopes=_context(conn,context);_decision(conn,binding.decision_row,stake_usd=risk.forex_cfg.stake_usd,extra_symbols=extra_symbols,forex_symbols=forex_symbols)
        if (scopes.get(binding.symbol)!=binding.scope or _row(conn,binding.key)!=_expected(binding,stake_usd=binding.stake_usd)
                or not 0<=now_ms-binding.created_ms<2000):
            raise ValueError('unknown_requires_fresh_exact_intent')
        exposure=risk.forex_intent_exposure(conn,pair_scopes=scopes,
            session_start_ms=context.session_start_ms,day_start_ms=now_ms//MS_PER_DAY*MS_PER_DAY,
            extra_symbols=extra_symbols,forex_symbols=forex_symbols,
            stake_usd=risk.forex_cfg.stake_usd)
        ctrl=observe_net(conn,context.control_session_id,now_ms,Decimal(exposure['net_pnl_usd']),
            limite_perda_diaria_usd=risk.forex_cfg.limite_perda_diaria_usd)
        _,pause=_state(conn,context.control_session_id)
        last=conn.execute('SELECT max(settled_ms) FROM forex_streak_events WHERE session_id=?',(context.control_session_id,)).fetchone()[0]
        if last is not None and now_ms<last:raise ValueError('clock_before_settlement')
        # Existing reservation is already included. Do not count the same $1 twice.
        allowed,reasons=risk.check_forex_session(net_pnl_usd=Decimal(exposure['net_pnl_usd']),
            reserved_count=exposure['reserved_count']-1,stake_usd=risk.forex_cfg.stake_usd,
            limite_perda_sessao_usd=risk.forex_cfg.limite_perda_sessao_usd)
        reasons=list(reasons)+risk.check_forex_limite_diario(conn,pair_scopes=scopes,now_ms=now_ms,reserved_count=exposure["reserved_count"]-1)
        # v22x36q (decisão do dono registrada): idem manager.py -
        # a pause do streak NUNCA bloqueia a DEMO (nem uma ja gravada).
        # Limite de perda manual configurado bloqueia o UNKNOWN (ordem de limite manual, stake A+); vazio=DESLIGADO nao gera razoes.
        reason=('forex_kill_switch' if ctrl['kill']
            else reasons[0] if reasons else None)
        if reason is None:
            cur=conn.execute("UPDATE order_intents SET state='unknown' WHERE idempotency_key=? AND state='intent'",(binding.key,))
            if cur.rowcount!=1:raise ValueError('unknown_transition_conflict')
            if _row(conn,binding.key)!=_expected(binding,'unknown',stake_usd=binding.stake_usd):raise ValueError('unknown_readback_failed')
    if reason is not None:raise ValueError(reason)
    if conn.execute('PRAGMA quick_check').fetchall()!=[('ok',)] or _row(conn,binding.key)!=_expected(binding,'unknown',stake_usd=binding.stake_usd):
        raise ValueError('unknown_durability_unconfirmed')
    return True


def persist_demo_dry_no_buy(conn,*,binding,context,now_ms,extra_symbols=None,forex_symbols=None):
    """t1c (decisão registrada): dry-dispatch resolve a reserva SEM ordem.

    So no modo --dry-dispatch do runner: o fluxo real chegou ao
    dispatch_validated e NENHUM frame de compra sai; a reserva vira
    resolved_no_buy (terminal) com a MESMA durabilidade das outras
    transicoes. Nunca usar fora do dry."""
    _time(now_ms,'now_ms');_durable(conn)
    if type(binding) is not ReservedDemoIntent:
        raise ValueError('typed_reservation_required')
    with _tx(conn):
        scopes=_context(conn,context);_decision(conn,binding.decision_row,stake_usd=binding.stake_usd,extra_symbols=extra_symbols,forex_symbols=forex_symbols)
        if (scopes.get(binding.symbol)!=binding.scope
                or _row(conn,binding.key)!=_expected(binding,stake_usd=binding.stake_usd)):
            raise ValueError('dry_requires_exact_intent')
        cur=conn.execute("UPDATE order_intents SET state='resolved_no_buy' WHERE idempotency_key=? AND state='intent'",(binding.key,))
        if cur.rowcount!=1:raise ValueError('dry_no_buy_transition_conflict')
        if _row(conn,binding.key)!=_expected(binding,'resolved_no_buy',stake_usd=binding.stake_usd):raise ValueError('dry_no_buy_readback_failed')
    if conn.execute('PRAGMA quick_check').fetchall()!=[('ok',)] or _row(conn,binding.key)!=_expected(binding,'resolved_no_buy',stake_usd=binding.stake_usd):
        raise ValueError('dry_no_buy_durability_unconfirmed')
    return True


def persist_demo_unknown_resolved_no_buy(conn,*,binding,context,now_ms,proof):
    """Opt-in (ODT_RECONCILIA_UNKNOWN, decisão registrada): unknown -> resolved_no_buy
    SOMENTE com prova da corretora (prova_sem_compra com status
    no_buy_proven). Grava a evidencia na mesma transacao. Sem prova =
    ValueError e o intent segue unknown (manual_review). Nunca por suposicao."""
    import json as _json
    _time(now_ms,'now_ms');_durable(conn)
    if type(binding) is not ReservedDemoIntent:
        raise ValueError('typed_reservation_required')
    if (type(proof) is not dict or proof.get('status')!='no_buy_proven' or proof.get('no_buy_proven') is not True
            or type(proof.get('evidence')) is not dict
            or proof['evidence'].get('reserved_ms')!=binding.created_ms
            or proof['evidence'].get('candidatos_portfolio')!=0 or proof['evidence'].get('candidatos_profit_table')!=0):
        raise ValueError('no_buy_proof_required')
    texto=_json.dumps(proof['evidence'],sort_keys=True,separators=(',',':'))
    with _tx(conn):
        scopes=_context(conn,context)
        if scopes.get(binding.symbol)!=binding.scope or _row(conn,binding.key)!=_expected(binding,'unknown',stake_usd=binding.stake_usd):
            raise ValueError('unknown_resolution_requires_exact_unknown')
        conn.execute('CREATE TABLE IF NOT EXISTS unknown_resolution_evidence(idempotency_key TEXT PRIMARY KEY,resolved_ms INTEGER NOT NULL,evidence TEXT NOT NULL)')
        conn.execute('INSERT INTO unknown_resolution_evidence(idempotency_key,resolved_ms,evidence) VALUES(?,?,?)',(binding.key,now_ms,texto))
        cur=conn.execute("UPDATE order_intents SET state='resolved_no_buy' WHERE idempotency_key=? AND state='unknown' AND contract_id IS NULL",(binding.key,))
        if cur.rowcount!=1:raise ValueError('unknown_resolution_transition_conflict')
        if _row(conn,binding.key)!=_expected(binding,'resolved_no_buy',stake_usd=binding.stake_usd):raise ValueError('unknown_resolution_readback_failed')
    if conn.execute('PRAGMA quick_check').fetchall()!=[('ok',)] or _row(conn,binding.key)!=_expected(binding,'resolved_no_buy',stake_usd=binding.stake_usd):
        raise ValueError('unknown_resolution_durability_unconfirmed')
    return True



def persist_demo_recusa_api_no_buy(conn,*,binding,context,now_ms,recusa):
    """v22x38 hotfix 5 (decisão registrada via assistente): unknown -> resolved_no_buy
    SOMENTE com a recusa EXPLICITA da corretora no slot do recibo do BUY:
    resposta de erro com codigo sanitizado, classe ErroApi, SEM contract_id
    (a resposta chega amarrada ao BUY sob o lock da sessao; Deriv retorna
    buy{contract_id} OU error - nunca os dois). Evidencia na mesma tx.
    Timeout/ambiguidade NUNCA entram aqui: sem prova = ValueError e o
    intent segue unknown (manual_review)."""
    import json as _json
    import re as _re
    _time(now_ms,'now_ms');_durable(conn)
    if type(binding) is not ReservedDemoIntent:
        raise ValueError('typed_reservation_required')
    if (type(recusa) is not dict
            or type(recusa.get('codigo')) is not str
            or not _re.fullmatch(r'[A-Za-z]{2,64}', recusa['codigo'])
            or recusa.get('classe') != 'ErroApi'
            or recusa.get('contract_id') is not None):
        raise ValueError('recusa_api_proof_required')
    texto=_json.dumps({'fonte':'erro_api_buy','codigo':recusa['codigo']},
                      sort_keys=True,separators=(',',':'))
    with _tx(conn):
        scopes=_context(conn,context)
        if scopes.get(binding.symbol)!=binding.scope or _row(conn,binding.key)!=_expected(binding,'unknown',stake_usd=binding.stake_usd):
            raise ValueError('recusa_api_requires_exact_unknown')
        conn.execute('CREATE TABLE IF NOT EXISTS unknown_resolution_evidence(idempotency_key TEXT PRIMARY KEY,resolved_ms INTEGER NOT NULL,evidence TEXT NOT NULL)')
        conn.execute('INSERT INTO unknown_resolution_evidence(idempotency_key,resolved_ms,evidence) VALUES(?,?,?)',(binding.key,now_ms,texto))
        cur=conn.execute("UPDATE order_intents SET state='resolved_no_buy' WHERE idempotency_key=? AND state='unknown' AND contract_id IS NULL",(binding.key,))
        if cur.rowcount!=1:raise ValueError('recusa_api_transition_conflict')
        if _row(conn,binding.key)!=_expected(binding,'resolved_no_buy',stake_usd=binding.stake_usd):raise ValueError('recusa_api_readback_failed')
    if conn.execute('PRAGMA quick_check').fetchall()!=[('ok',)] or _row(conn,binding.key)!=_expected(binding,'resolved_no_buy',stake_usd=binding.stake_usd):
        raise ValueError('recusa_api_durability_unconfirmed')
    return True

def reconcilia_unknown_opt_in(conn,*,binding,context,now_ms,portfolio_raw,portfolio_request_id,
                              profit_raw,profit_request_id,known_contract_ids=(),env=None):
    """Orquestra a reconciliacao do unknown (opt-in ODT_RECONCILIA_UNKNOWN=1).
    Desligado = 'desligado', nada lido nem gravado. Ligado: prova da corretora
    (respostas read-only ja obtidas) -> resolved_no_buy com evidencia, ou
    manual_review (intent segue unknown). Devolve dict com status."""
    import os as _os
    from engine.data.deriv_demo_reconciliation import prova_sem_compra
    if (_os.environ if env is None else env).get('ODT_RECONCILIA_UNKNOWN')!='1':
        return dict(status='desligado')
    proof=prova_sem_compra(portfolio_raw,profit_raw,portfolio_request_id=portfolio_request_id,
        profit_request_id=profit_request_id,reserved_ms=binding.created_ms,observed_ms=now_ms,
        known_contract_ids=known_contract_ids)
    if proof['status']!='no_buy_proven':
        return dict(status='manual_review',motivo=proof['motivo'])
    persist_demo_unknown_resolved_no_buy(conn,binding=binding,context=context,now_ms=now_ms,proof=proof)
    return dict(status='resolved_no_buy',motivo=proof['motivo'])


def persist_demo_corte_no_buy(conn,*,binding,context,now_ms,extra_symbols=None,forex_symbols=None):
    """Corte da variante (opt-in): a compra NAO sai e a reserva vira
    resolved_no_buy (terminal) pela MESMA transicao exata do dry. So pode
    ser chamada ANTES do one-shot da boundary (intent ainda reserved)."""
    return persist_demo_dry_no_buy(conn,binding=binding,context=context,now_ms=now_ms,
        extra_symbols=extra_symbols,forex_symbols=forex_symbols)


def persist_demo_buy_receipt(conn,*,binding,context,receipt):
    """Save exact correlated CID only. Remains bought_unrecorded and blocks pair.

    No orders row invented from absent epoch/duration fields. Future reconciler
    must supply verified settlement before the intent can become terminal.
    """
    _durable(conn)
    if type(binding) is not ReservedDemoIntent or type(receipt) is not DemoBuyReceipt:
        raise ValueError('typed_receipt_required')
    if (type(receipt.contract_id) is not int or not 0<receipt.contract_id<=2**53
            or type(receipt.buy_price) is not Decimal or not receipt.buy_price.is_finite() or not 0<receipt.buy_price<=Decimal('999999.99') or receipt.account_ref!=_account_ref(binding.scope)):
        raise ValueError('receipt_binding_mismatch')
    with _tx(conn):
        scopes=_context(conn,context)
        if scopes.get(binding.symbol)!=binding.scope:raise ValueError('receipt_pair_mismatch')
        row=_row(conn,binding.key)
        if row not in (_expected(binding,'unknown',stake_usd=binding.stake_usd),_expected(binding,'bought_unrecorded',receipt.contract_id,stake_usd=binding.stake_usd)):
            raise ValueError('receipt_transition_conflict')
        if conn.execute('SELECT 1 FROM order_intents WHERE contract_id=? AND idempotency_key<>?',(receipt.contract_id,binding.key)).fetchone():
            raise ValueError('duplicate_contract_id')
        conn.execute("UPDATE order_intents SET state='bought_unrecorded',contract_id=? WHERE idempotency_key=?",(receipt.contract_id,binding.key))
        if receipt.buy_price!=Decimal(1):
            # v22x37zg: stake != 1 fica gravado por contrato (settlement e
            # restart o leem); stake 1 nao toca o schema (byte-identico).
            conn.execute('CREATE TABLE IF NOT EXISTS contract_stake(contract_id INTEGER PRIMARY KEY,stake TEXT NOT NULL)')
            conn.execute('INSERT OR IGNORE INTO contract_stake(contract_id,stake) VALUES(?,?)',(receipt.contract_id,format(receipt.buy_price.normalize(),'f')))
            got=conn.execute('SELECT stake FROM contract_stake WHERE contract_id=?',(receipt.contract_id,)).fetchone()
            if got is None or Decimal(got[0])!=receipt.buy_price:raise ValueError('receipt_stake_conflict')
        if _row(conn,binding.key)!=_expected(binding,'bought_unrecorded',receipt.contract_id,stake_usd=binding.stake_usd):
            raise ValueError('receipt_readback_failed')
    if conn.execute('PRAGMA quick_check').fetchall()!=[('ok',)] or _row(conn,binding.key)!=_expected(binding,'bought_unrecorded',receipt.contract_id,stake_usd=binding.stake_usd):
        raise ValueError('receipt_durability_unconfirmed')
    return True


_BOOT_ROW_SQL=('SELECT scope,decision_id,proposal_id,ask_price,created_ms,state,contract_id'
               ' FROM order_intents WHERE idempotency_key=?')


def reconcilia_boot_intent_pendente(conn,*,key,portfolio_raw,profit_raw,
                                    portfolio_request_id,profit_request_id,observed_ms):
    """Boot-reconcile (ordem do dono 14:24:37 + 14:58:07): uma linha
    'intent' pendente (contract_id NULL — crash no meio do slot ou chave
    legada ':decision:' importada pela migracao 1.0.0->1.1.0 da #291) NAO
    pode bloquear o par para sempre. O boot reconcilia com a leitura
    READ-ONLY da Deriv (portfolio + profit_table ja obtidas pelo chamador)
    e so entao grava o desfecho, com motivo e evidencia na MESMA
    transacao: contrato liquidado (1 candidato vendido na janela) ->
    'settled' com o contract_id da prova; contrato que nunca existiu (0
    candidatos nas duas leituras) -> 'resolved_no_buy' (abandonada).
    Qualquer outra forma = manual_review, a linha segue pendente
    (fail-closed). Idempotente: linha ja terminal = 'noop' com ZERO
    escrita — rodar duas vezes seguidas no boot da o MESMO estado. NUNCA
    buy, NUNCA retry, NUNCA ordem nova."""
    import hashlib as _hashlib
    import json as _json
    from engine.data.deriv_demo_reconciliation import analisa_boot_pendente
    _time(observed_ms,'observed_ms');_durable(conn)
    if type(key) is not str or not key:raise ValueError('boot_key_required')
    row=conn.execute(_BOOT_ROW_SQL,(key,)).fetchone()
    if row is None:return dict(status='sem_linha')
    if row[5]!='intent' or row[6] is not None:
        return dict(status='noop',state=row[5])
    out=analisa_boot_pendente(portfolio_raw,profit_raw,
        portfolio_request_id=portfolio_request_id,profit_request_id=profit_request_id,
        reserved_ms=row[4],observed_ms=observed_ms)
    if out['status']=='manual_review':
        return dict(status='manual_review',motivo=out['motivo'])
    texto=_json.dumps(out['evidence'],sort_keys=True,separators=(',',':'))
    if out['status']=='boot_settled':
        profit=format(out['profit'].normalize(),'f')
        st={'WIN':'won','LOSS':'lost','TIE':'tie'}[out['result']]
        canon=_json.dumps(dict(contract_id=out['contract_id'],
            transaction_id=out['transaction_id'],
            buy_price=format(out['buy_price'].normalize(),'f'),
            sell_price=format(out['sell_price'].normalize(),'f'),
            profit=profit,purchase_time=out['purchase_time'],
            sell_time=out['sell_time'],status=out['result'],
            source='Deriv_profit_table_boot'),
            sort_keys=True,separators=(',',':'),allow_nan=False)
        digest=_hashlib.sha256(canon.encode()).hexdigest()
    with _tx(conn):
        atual=conn.execute(_BOOT_ROW_SQL,(key,)).fetchone()
        if atual!=row:raise ValueError('boot_reconcile_transition_conflict')
        conn.execute('CREATE TABLE IF NOT EXISTS boot_reconcile_evidence('
                     'idempotency_key TEXT PRIMARY KEY,resolved_ms INTEGER NOT NULL,'
                     'motivo TEXT NOT NULL,evidence TEXT NOT NULL)')
        conn.execute('INSERT INTO boot_reconcile_evidence VALUES(?,?,?,?)',
                     (key,observed_ms,out['motivo'],texto))
        if out['status']=='boot_settled':
            cur=conn.execute("UPDATE order_intents SET state='settled',contract_id=?,"
                "settle_profit=?,settle_status=?,settle_epoch=?,settle_digest=?"
                " WHERE idempotency_key=? AND state='intent' AND contract_id IS NULL",
                (out['contract_id'],profit,st,out['sell_time'],digest,key))
        else:
            cur=conn.execute("UPDATE order_intents SET state='resolved_no_buy'"
                " WHERE idempotency_key=? AND state='intent' AND contract_id IS NULL",(key,))
        if cur.rowcount!=1:raise ValueError('boot_reconcile_transition_conflict')
        lido=conn.execute(_BOOT_ROW_SQL,(key,)).fetchone()
        esperado=(row[:5]+(('settled',out['contract_id']) if out['status']=='boot_settled'
                           else ('resolved_no_buy',None)))
        if lido!=esperado:raise ValueError('boot_reconcile_readback_failed')
    if conn.execute('PRAGMA quick_check').fetchall()!=[('ok',)]:
        raise ValueError('boot_reconcile_durability_unconfirmed')
    return dict(status='settled' if out['status']=='boot_settled' else 'resolved_no_buy',
                motivo=out['motivo'],retry_buy=False)
