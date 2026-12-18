"""Default-OFF dedicated DEMO dispatch kernel, not a connected session or grant.

No auth, connection, receive loop, scheduler or UI. One bound intent, one write,
UNKNOWN before bytes. The future owner must supply current verified session
checks and evidence; a callback or fixture is not proof of account authority.
"""
import json
from decimal import Decimal
import math
import re
from engine.data.deriv_demo_write_boundary import StopWriteBoundary
from engine.data.deriv_demo_reconciliation import parse_demo_buy_receipt,parse_demo_profit_table,parse_demo_poc_settlement,DemoSettlementEvidence,DemoBuyReceipt
from engine.application.forex_demo_dispatch_ledger import ReservedDemoIntent,persist_demo_unknown,persist_demo_buy_receipt,persist_demo_corte_no_buy,_account_ref,stake_de_valor
from engine.application.forex_decision_evidence import bind_dispatch_evidence, EvidenceBindingError


# Margem do 1o guard (antes do one-shot/persist_unknown): corte - 5 s, para
# que o corte quase sempre seja pego antes de existir intent unknown; o guard
# final da boundary segue no corte exato como rede.
MARGEM_CORTE_1O_GUARD_MS=5000


class _FrescorIntentExpirado(ValueError):
    """issue 251: recusa EXATA de frescor do unknown (ledger).

    Subclasse de ValueError para compatibilidade com asserts existentes;
    permite distinguir SOMENTE a recusa de frescor de outros erros pre-send.
    """


class DemoDispatchKernel:
    def __init__(self,*,conn,binding,context,risk,boundary,ws,evidence_provider,session_guard,utc_ms,request_id,extra_symbols=None,cycle_id=None,price=None,
                forex_symbols=None,corte_ms=None):
        if (type(binding) is not ReservedDemoIntent or type(boundary) is not StopWriteBoundary
                or not all(callable(v) for v in (evidence_provider,session_guard,utc_ms))
                or type(request_id) is not int or not 0<request_id<=2**53
                or re.fullmatch(r'[A-Za-z0-9_-]{1,128}',binding.proposal_id) is None):
            raise ValueError('explicit_dispatch_kernel_dependencies_required')
        if not (extra_symbols is None or type(extra_symbols) is frozenset):
            raise ValueError('explicit_dispatch_kernel_dependencies_required')
        # v22x37b (decisão registrada): forex_symbols ADITIVO sobre o
        # namespace frx (universo de 25); default None = legado.
        if not (forex_symbols is None or (type(forex_symbols) is frozenset
                and all(type(s) is str and s.startswith('frx')
                        for s in forex_symbols))):
            raise ValueError('explicit_dispatch_kernel_dependencies_required')
        self._conn=conn;self._binding=binding;self._context=context;self._risk=risk
        self._boundary=boundary;self._ws=ws;self._evidence=evidence_provider;self._session=session_guard
        self._clock=utc_ms;self._rid=request_id;self._attempted=False;self._written=False;self._receipt=None
        # v22x18 (Driver 07:31 + decisão registrada): recusa do guard ANTES do
        # one-shot da boundary (sem UNKNOWN persistido, sem byte no fio)
        # NAO e attempted_unknown - classificacao propria.
        self._pre_send_refused=False
        self._extra=extra_symbols
        self._forex=forex_symbols
        # v22d (registro:19 achado 2 + contrato): cycle_id CONFIAVEL,
        # fixado na construcao para ESTE intent exato; ambos os guards
        # rejeitam evidencia de outro ciclo (string em log nao basta).
        if cycle_id is not None and (type(cycle_id) is not str or not cycle_id):
            raise ValueError('invalid_cycle_id')
        self._cycle_id=cycle_id
        # v22x36f (registroitem 1): teto de preco do buy =
        # stake configurado; default None -> 1 (legado byte-identico).
        if price is None:
            price = 1
        if (type(price) not in (int, float) or isinstance(price, bool)
                or not math.isfinite(price) or price <= 0):
            raise ValueError('invalid_price_cap')
        self._price = price
        # Corte da variante (opt-in): ultimo guard da boundary recusa
        # agora >= corte (epoch ms). None = identico ao legado.
        if not (corte_ms is None or (type(corte_ms) is int and corte_ms > 0)):
            raise ValueError('invalid_corte_ms')
        self._corte_ms=corte_ms
        self._guard_chamadas=0
        # issue 251: motivo da recusa pre-send (None = sem recusa registrada).
        self.dispatch_refusal_reason=None
        self.dispatch_refusal_detail=None

    @property
    def written(self):
        # Read-only truth for post-failure reporting: the buy frame went out.
        return self._written

    @property
    def dispatch_state(self):
        # 'written' only after the boundary returned; 'attempted_unknown' once
        # the one-shot was consumed (UNKNOWN persisted, bytes may have left on
        # a post-send drain failure); never a no-buy claim either way.
        # v22x18: 'refused_pre_send' = guard recusou ANTES do one-shot da
        # boundary - PROVADO que nada saiu (sem UNKNOWN, sem frame).
        if self._written:
            return 'written'
        if self._pre_send_refused:
            return 'refused_pre_send'
        if self._attempted:
            return 'attempted_unknown'
        return 'not_attempted'

    def _guard(self):
        # Callback MUST be synchronous and must check the exact same account,
        # socket, generation and owner. Future dedicated session owns this proof.
        if self._session(_account_ref(self._binding.scope),self._ws) is not True:
            raise ValueError('dispatch_verified_session_changed')
        # v22x18 (Driver 07:31, decisão registrada): now_ms capturado UMA vez
        # e passado ao provider - nunca duas leituras do relogio (a
        # corrida de 1ms entre elas derrubou o dispatch real 07:30). A
        # comparacao abaixo prova que o provider carimbou ESTE instante
        # (evidencia velha/cacheada com now_ms proprio segue recusada).
        now=self._clock()
        self._guard_chamadas+=1
        _lim=self._corte_ms
        if _lim is not None and self._guard_chamadas==1:
            _lim=_lim-MARGEM_CORTE_1O_GUARD_MS
        if _lim is not None and now >= _lim:
            raise ValueError('dispatch_corte_atingido')
        args=self._evidence(now)
        if type(args) is not dict or 'conn' in args:raise ValueError('current_dispatch_evidence_required')
        if self._cycle_id is not None:
            cc=args.get('cycle_context')
            if (type(cc) is not dict or cc.get('cycle_id')!=self._cycle_id
                    or cc.get('current_cycle_id')!=self._cycle_id):
                raise ValueError('dispatch_cycle_mismatch')
        if 'stake_usd' in args and stake_de_valor(args['stake_usd'])!=self._binding.stake_usd:
            raise ValueError('stake_mismatch_binding')
        evidence=bind_dispatch_evidence(conn=self._conn,extra_symbols=self._extra,
                                        forex_symbols=self._forex,**dict(args,stake_usd=self._binding.stake_usd))
        data=json.loads(evidence.canonical_json)
        if (tuple(data['persisted_row'])!=self._binding.decision_row
                or evidence.symbol!=self._binding.symbol or args['now_ms']!=now):
            raise ValueError('dispatch_exact_current_decision_required')
        return True

    async def dispatch_once(self):
        if self._attempted:raise ValueError('dispatch_attempt_already_consumed')
        self._attempted=True
        def unknown():
            try:
                return persist_demo_unknown(self._conn,binding=self._binding,context=self._context,risk=self._risk,now_ms=self._clock(),
                extra_symbols=self._extra,forex_symbols=self._forex)
            except ValueError as exc:
                # issue 251: SOMENTE a recusa exata de frescor (mensagem
                # unica) vira tipo proprio; outros erros continuam intactos.
                if exc.args==('unknown_requires_fresh_exact_intent',):
                    raise _FrescorIntentExpirado(*exc.args) from exc
                raise
        request=dict(buy=self._binding.proposal_id,price=self._price,req_id=self._rid)
        try:
            await self._boundary.write_once(ws=self._ws,text=json.dumps(request,sort_keys=True,separators=(',',':')),
                final_guard=self._guard,persist_unknown=unknown)
        except EvidenceBindingError as _ebe:
            if _ebe.args==('tokei_blocked',):
                self.dispatch_refusal_reason='tokei_blocked'
                self.dispatch_refusal_detail=getattr(
                    _ebe,'guard_reason_code',None)
            # v22x37zz32 (issue 64): final_guard negou o buy ANTES de qualquer
            # frame sair -> a reserva vai para 'resolved_no_buy' na MESMA
            # transacao do desfecho (persist_demo_corte_no_buy, a mesma dos
            # cortes e de scripts/resolve_reserva_orfa.py). So com boundary
            # NAO usada: UNKNOWN persistido = bytes possiveis, nunca no-buy.
            # Fail-closed: se a resolucao falhar, o erro sobe (nunca engolir).
            if not self._boundary.used:
                persist_demo_corte_no_buy(self._conn,binding=self._binding,context=self._context,now_ms=self._clock(),
                    extra_symbols=self._extra,forex_symbols=self._forex)
                self._pre_send_refused=True
            raise
        except _FrescorIntentExpirado:
            # issue 251: write_once marca used=True ANTES de chamar a funcao
            # real; a recusa de frescor acontece ANTES de qualquer write
            # (rollback no ledger). Este e o UNICO erro do caminho unknown
            # que prova pre-send sem bytes. Resolve como corte (no-buy),
            # registra o motivo e re-levanta (nunca engolir). Outros erros
            # continuam no except generico (nunca no-buy).
            persist_demo_corte_no_buy(self._conn,binding=self._binding,context=self._context,now_ms=self._clock(),
                extra_symbols=self._extra,forex_symbols=self._forex)
            self._pre_send_refused=True
            self.dispatch_refusal_reason='dispatch_tardio_frescor'
            raise
        except Exception:
            # v22x18: boundary NAO usada = recusa pre-envio (nada saiu);
            # boundary usada = UNKNOWN persistido, bytes possiveis -
            # attempted_unknown, NUNCA alegar no-buy.
            if not self._boundary.used:
                self._pre_send_refused=True
            raise
        self._written=True
        return dict(status='written_unknown_awaiting_receipt',environment='demo',retry_buy=False,
            broker_acceptance_verified=False,execution_allowed=False,purchase_allowed=False)

    def adopt_reconciled(self,*,contract_id,buy_price):
        """issue 70: recuperacao pos-perda do recibo
        (race da borda) - a reconciliacao read-only achou EXATAMENTE 1
        contrato aberto na janela (achado_unico_na_janela). Persiste pelo
        MESMO caminho do recibo (persist_demo_buy_receipt, todos os guards) e
        o fluxo segue para o settlement normal (POC). Exige dispatch
        'written' e nenhum recibo previo; NUNCA reenvia buy."""
        if not self._attempted or not self._written:raise ValueError('adopt_requires_written')
        if self._receipt is not None:raise ValueError('dispatch_conflicting_buy_receipt')
        if type(buy_price) is not Decimal:raise ValueError('typed_price_required')
        # Criterio do dono: o recibo grava o buy_price REAL lido do
        # portfolio (verdade da Deriv); o ask da proposta fica em campo
        # SEPARADO (proposal_ask) para auditoria.
        ask=Decimal(1) if self._price==1 else Decimal(repr(self._price))
        receipt=DemoBuyReceipt(contract_id,_account_ref(self._binding.scope),self._rid,
            buy_price,proposal_ask=ask)
        persist_demo_buy_receipt(self._conn,binding=self._binding,context=self._context,receipt=receipt)
        self._receipt=receipt
        return dict(status='bought_unrecorded_awaiting_settlement',environment='demo',
            retry_buy=False,execution_allowed=False,purchase_allowed=False,reconciled=True,
            proposal_ask=ask)

    def record_buy_receipt(self,raw):
        # Drain cancellation may leave a real frame. Permit saving a later exact
        # receipt after any attempted write; ledger refuses if UNKNOWN absent.
        if not self._attempted:raise ValueError('dispatch_not_attempted')
        receipt=parse_demo_buy_receipt(raw,request_id=self._rid,proposal_id=self._binding.proposal_id,
            account_ref=_account_ref(self._binding.scope),
            stake=None if self._price==1 else Decimal(repr(self._price)))
        if self._receipt is not None and self._receipt!=receipt:raise ValueError('dispatch_conflicting_buy_receipt')
        persist_demo_buy_receipt(self._conn,binding=self._binding,context=self._context,receipt=receipt)
        self._receipt=receipt
        return dict(status='bought_unrecorded_awaiting_settlement',environment='demo',retry_buy=False,
            execution_allowed=False,purchase_allowed=False)

    @property
    def contract_id(self):
        # v22x30 (decisão registrada): cid do recibo para a leitura POC do
        # loop de settlement; None antes do recibo (nunca inventado).
        return None if self._receipt is None else self._receipt.contract_id

    def reconcile_poc(self,raw,*,request_id,observed_ms):
        # v22x30 (decisão registrada): settlement pela proposal_open_contract
        # (fonte principal); mesmo contrato do reconcile_profit_table.
        if self._receipt is None:
            return dict(status='manual_review_unknown_contract_id',no_buy_proven=False,retry_buy=False,
                execution_allowed=False,purchase_allowed=False)
        result=parse_demo_poc_settlement(raw,request_id=request_id,contract_id=self._receipt.contract_id,
            account_ref=self._receipt.account_ref,reserved_ms=self._binding.created_ms,observed_ms=observed_ms,
            **({} if self._receipt.buy_price==1 else dict(stake=self._receipt.buy_price)))
        if type(result) is DemoSettlementEvidence:return result
        return dict(result,execution_allowed=False,purchase_allowed=False)

    def reconcile_profit_table(self,raw,*,request_id,observed_ms):
        if self._receipt is None:
            return dict(status='manual_review_unknown_contract_id',no_buy_proven=False,retry_buy=False,
                execution_allowed=False,purchase_allowed=False)
        result=parse_demo_profit_table(raw,request_id=request_id,contract_id=self._receipt.contract_id,
            account_ref=self._receipt.account_ref,reserved_ms=self._binding.created_ms,observed_ms=observed_ms,
            **({} if self._receipt.buy_price==1 else dict(stake=self._receipt.buy_price)))
        # Settlement application is a later separate block. Never clear exposure
        # or manufacture an orders row from just a parser result.
        if type(result) is DemoSettlementEvidence:return result
        return dict(result,execution_allowed=False,purchase_allowed=False)


def create_demo_dispatch_kernel(*,enabled=False,**kwargs):
    if type(enabled) is not bool:raise ValueError('strict_dispatch_flag_required')
    if not enabled:return None
    return DemoDispatchKernel(**kwargs)
