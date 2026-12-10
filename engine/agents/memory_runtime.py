"""Finite bridge from confirmed demo settlement evidence to scoped memory.

No proxy/public-candle outcome, backtest or syntheticfixture is a broker result.
Unscoped legacy journal entries cannot settle memory. No network or orders.

P0 reforçado (revisão dev A): escopo verified exige valores EXATOS
Deriv/DEMO/rise_fall E prova de outcome verificado persistida (join
decisions/orders/signals/journal com evaluation_scope exato, won/epoch_close
consistentes). Escopo sozinho, ambiente real, família errada ou marcação
direta sem evidência NUNCA alimentam a memória verificada.
"""
import json,math,sqlite3
from engine.agents.llm import BudgetedLlmClient
from engine.agents.memory_ledger import read_cut_ts as _read_cut_ts
from engine.ops.cut_epoch import read_cut_signal_id
from engine.agents.memory import Reflector

_EXPECTED_BASE = dict(broker='deriv', product='options',
                      contract_family='rise_fall', environment='demo')


def _asset_class_from_symbol(symbol: str) -> str:
    """Derive asset class from symbol: frx prefix = forex, otherwise synthetic_index."""
    if type(symbol) is not str or not symbol:
        raise ValueError('nonempty symbol required')
    return 'forex' if symbol.startswith('frx') else 'synthetic_index'


def _verified_scope(scope) -> bool:
    """Escopo normalizado que DECLARA contrato DEMO confirmado: valores exatos
    de corretora/ambiente/família, símbolo e duração válidos. Qualquer desvio
    (environment real, broker/product qualquer, tipo errado) reprova."""
    if not isinstance(scope, dict):
        return False
    if scope.get('provenance_class') != 'confirmed_demo_contract':
        return False
    for k, v in _EXPECTED_BASE.items():
        if scope.get(k) != v:
            return False
    # Validate symbol BEFORE deriving class
    sym = scope.get('symbol')
    if type(sym) is not str or not sym:
        return False
    # Require scope.asset_class matches derived from symbol
    if scope.get('asset_class') != _asset_class_from_symbol(sym):
        return False
    if type(scope.get('duration_s')) is not int or scope['duration_s'] <= 0:
        return False
    return True


def _journal_results_by_contract(conn):
    """Mapa contract_id -> (payload_dict, recorded_ms) dos results do journal.
    Varredura LINEAR (sem produto cruzado ops×results): o primeiro result
    válido por contract_id vence; duplicados são ignorados."""
    results = {}
    try:
        rows = conn.execute(
            "SELECT payload, ts FROM journal WHERE kind='result'"
            " ORDER BY ts ASC").fetchall()
    except sqlite3.OperationalError:
        return results
    for payload, recorded_ms in rows:
        try:
            result = json.loads(payload)
        except (ValueError, TypeError):
            continue
        if not isinstance(result, dict):
            continue
        cid = result.get('contract_id')
        if type(cid) is not int or cid in results:
            continue
        results[cid] = (result, recorded_ms)
    return results


def _evidence(store):
    """yield (signal_id, won, epoch_close, decided_ts) com prova PERSISTIDA de
    outcome verificado: join com journal da corretora, evaluation_scope exato,
    contract_id e consistência temporal. Serve à marcação e à seleção de
    reflexão — registro pendente independente de já ter outcome marcado.
    Sem produto cruzado: results indexados por contract_id antes do join."""
    try:
        rows = store.conn.execute(
            "SELECT m.signal_id,m.scope,m.decided_ts,o.contract_id,o.status,"
            "o.duration_s,s.symbol FROM agent_memory m"
            " JOIN decisions d ON CAST(d.signal_id AS TEXT)=m.signal_id"
            " JOIN orders o ON o.decision_id=d.id"
            " JOIN signals s ON s.id=d.signal_id"
            " WHERE m.status='pending' AND o.status IN ('won','lost')"
            " AND d.signal_id>?"
            " ORDER BY m.decided_ts ASC LIMIT 1000",
            (read_cut_signal_id(store.conn),)).fetchall()
    except sqlite3.OperationalError:
        return
    results = _journal_results_by_contract(store.conn)
    seen = set()
    for signal_id, scope_text, decided, cid, status, duration, symbol in rows:
        try:
            scope = json.loads(scope_text)
            if not isinstance(scope, dict) or cid in seen:
                continue
            entry = results.get(cid)
            if entry is None:
                continue
            result, recorded_ms = entry
            seen.add(cid)
            # origem broker autenticada OBRIGATÓRIA: fixture/paper/resultado
            # sem marca de adapter verificado NUNCA vira memória verificada
            if result.get('source_adapter_origin') != 'deriv_demo_broker':
                continue
            expected = dict(_EXPECTED_BASE, symbol=symbol, duration_s=duration, asset_class=_asset_class_from_symbol(symbol))
            if result.get('evaluation_scope') != expected:
                continue
            if any(scope.get(k) != expected[k] for k in
                   ('broker', 'asset_class', 'product', 'contract_family',
                    'environment', 'duration_s')):
                continue
            if scope.get('provenance_class') != 'confirmed_demo_contract':
                continue
            won = result.get('won')
            close = result.get('epoch_close')
            if (type(won) is not bool or type(close) is not int
                    or close < decided or close > recorded_ms // 1000):
                continue
            if (status == 'won') != won:
                continue
            yield signal_id, won, close, decided, cid
        except (ValueError, TypeError, KeyError):
            continue


def mark_verified_journal_outcomes(store,*,limit=20):
    if type(limit) is not int or not 1<=limit<=20:raise ValueError('bounded settlement batch required')
    changed = []
    for signal_id, won, close, _decided, _cid in _evidence(store):
        if len(changed) >= limit:
            break
        if store.mark_outcome(signal_id, 'win' if won else 'loss', resolved_ts=close):
            changed.append(signal_id)
    return changed


def verified_settleable_ids(store, *, limit: int = 20, conflicts: list | None = None) -> list[str]:
    """signal_ids pendentes COM outcome cuja reflexão é permitida: escopo
    verified EXATO, prova persistida (join) E igualdade exata outcome/
    resolved_ts contra a prova. Contradição (broker diz win, memória diz
    loss) NUNCA reflete: vai para `conflicts` como alerta. Inclui registros
    marcados em rodadas anteriores (lote interrompido retoma sem re-marcar).
    Proxy/legado/escopo falso/sem evidência nunca entram."""
    if type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError('bounded settlement batch required')
    proven = {signal_id: (won, close) for signal_id, won, close, _, _ in _evidence(store)}
    if not proven:
        return []
    try:
        rows = store.conn.execute(
            "SELECT signal_id, scope, outcome, resolved_ts FROM agent_memory"
            " WHERE status='pending' AND outcome IS NOT NULL"
            " ORDER BY decided_ts LIMIT 1000").fetchall()
    except sqlite3.OperationalError:
        return []
    out = []
    for signal_id, scope_text, outcome, resolved_ts in rows:
        if len(out) >= limit:
            break
        proof = proven.get(signal_id)
        if proof is None:
            continue
        won, close = proof
        expected_outcome = 'win' if won else 'loss'
        if outcome != expected_outcome or resolved_ts != close:
            if conflicts is not None:
                conflicts.append({'signal_id': signal_id, 'stored': outcome,
                                  'proven': expected_outcome})
            continue
        try:
            scope = json.loads(scope_text)
        except (ValueError, TypeError):
            continue
        if _verified_scope(scope):
            out.append(signal_id)
    return out


def _contract_evidence(conn, alerts=None):
    """Prova de settlement DEMO verificado pelo caminho NORMAL: join
    decision_snapshots (P2)/decisions/orders/signals, SEM produto cruzado com
    o journal (results indexados por contract_id) e SEM depender de
    agent_memory pendente. Mesmas exigências de consistência do P0, mais:
    scope do SNAPSHOT compatível (fixture/paper/outro mercado com mesmo
    operation id NÃO herda resultado DEMO), binding de conta autenticada
    (account_ref pseudônimo da sessão — ausente = rejeitado com alerta,
    NUNCA identidade compartilhada inventada) e parse de
    profit/amount/currency/payout (ausente = None, NUNCA 0)."""
    try:
        rows = conn.execute(
            "SELECT snap.operation_id,snap.captured_ts,snap.scope_key,"
            " o.contract_id,o.status,o.duration_s,s.symbol"
            " FROM decision_snapshots snap"
            " JOIN decisions d ON CAST(d.signal_id AS TEXT)=snap.operation_id"
            " JOIN orders o ON o.decision_id=d.id"
            " JOIN signals s ON s.id=d.signal_id"
            " WHERE o.status IN ('won','lost')"
            " AND snap.operation_id NOT IN (SELECT operation_id FROM"
            "   trade_events WHERE kind='operation_outcome')"
            " AND snap.ingested_ts>? AND d.signal_id>?"
            " ORDER BY snap.captured_ts ASC LIMIT 1000",
            (_read_cut_ts(conn), read_cut_signal_id(conn))).fetchall()
    except sqlite3.OperationalError:
        return
    results = _journal_results_by_contract(conn)
    seen = set()
    for op_id, decided, scope_key_text, cid, status, duration, symbol in rows:
        try:
            if cid in seen:
                continue
            entry = results.get(cid)
            if entry is None:
                continue
            result, recorded_ms = entry
            # origem broker autenticada OBRIGATÓRIA (fixture é separada na
            # fonte; sem a marca do adapter verificado não entra)
            if result.get('source_adapter_origin') != 'deriv_demo_broker':
                continue
            expected = dict(_EXPECTED_BASE, symbol=symbol, duration_s=duration, asset_class=_asset_class_from_symbol(symbol))
            # escopo do SNAPSHOT compatível: mesmo broker/classe/produto/
            # família/ambiente/símbolo/duração do contrato avaliado
            snap_scope = json.loads(scope_key_text)
            if (not isinstance(snap_scope, dict) or any(
                    snap_scope.get(k) != v for k, v in expected.items())):
                continue
            seen.add(cid)
            if result.get('evaluation_scope') != expected:
                continue
            won = result.get('won')
            close = result.get('epoch_close')
            if (type(won) is not bool or type(close) is not int
                    or close < decided or close > recorded_ms // 1000):
                continue
            if (status == 'won') != won:
                continue
            profit = result.get('profit')
            if (profit is not None and (isinstance(profit, bool)
                    or not isinstance(profit, (int, float))
                    or not math.isfinite(profit))):
                continue  # profit real finito ou AUSENTE (null), nunca 0
            account = result.get('account_ref')
            if not isinstance(account, str) or not account:
                if alerts is not None:
                    alerts.append({'contract_id': cid,
                                   'reason': 'missing_account_binding'})
                continue  # sem binding autenticado NÃO entra; nunca 'demo'
            yield (str(op_id), won, close, int(decided), cid, profit,
                   result.get('currency'), result.get('payout'),
                   result.get('amount'), account)
        except (ValueError, TypeError, KeyError):
            continue


def link_verified_outcomes_to_ledger(store, ledger, *, limit: int = 20,
                                     alerts: list | None = None) -> list[str]:
    """P2: settlement DEMO verificado vira memória factual IMEDIATA no ledger
    (sem aguardar consolidação noturna nem reflexão LLM): outcome verificado
    por contrato + evento operation_outcome ligado à operação. Idempotente;
    account NUNCA gravada (pseudônimo HMAC local no ledger)."""
    if type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError('bounded settlement batch required')
    conn = store.conn if hasattr(store, 'conn') else store
    # dedupe: operações já ligadas NÃO consomem o lote (cursor avança,
    # o 21º nunca esfomeia atrás dos primeiros) — reforçado no SQL do
    # _contract_evidence (NOT IN já ligadas) e aqui em memória
    already = {r[0] for r in conn.execute(
        "SELECT DISTINCT operation_id FROM trade_events"
        " WHERE kind='operation_outcome'").fetchall()}
    linked = []
    for (signal_id, won, close, _decided, cid, profit, currency, payout,
         amount, account) in _contract_evidence(conn, alerts=alerts):
        if len(linked) >= limit:
            break
        if signal_id in already:
            continue
        evidence_id = ledger.record_verified_outcome(
            account_id=account, contract_id=cid, event_kind='settlement',
            payload={'won': won, 'epoch_close': close, 'profit': profit,
                     'currency': currency, 'payout': payout, 'amount': amount,
                     'signal_id': str(signal_id)})
        # captured_ts = chegada REAL (clock do ledger); epoch_close fica no
        # payload como dado — NUNCA backdated
        ledger.link_operation_outcome(
            operation_id=str(signal_id),
            payload={'won': won, 'profit': profit, 'evidence': evidence_id,
                     'epoch_close': close, 'currency': currency,
                     'payout': payout, 'amount': amount})
        linked.append(signal_id)
    return linked


async def settle_verified_memory(store,client,model,*,max_calls=2,ledger=None):
    """Explicit finite reflection continuation, never automatic paid fallback.
    P0: reflexão só sobre a allowlist de escopo verified EXATO com prova
    persistida — mark seguido de drain irrestrito refletiria proxy/legado."""
    changed=mark_verified_journal_outcomes(store,limit=max_calls)
    evidence_alerts: list = []
    linked = (link_verified_outcomes_to_ledger(store, ledger, limit=max_calls,
                                               alerts=evidence_alerts)
              if ledger is not None else [])
    bounded=BudgetedLlmClient(client,max_calls)
    conflicts: list = []
    eligible=verified_settleable_ids(store,limit=max_calls,conflicts=conflicts)
    settled=await store.settle_pending(Reflector(bounded,model),limit=max_calls,eligible_ids=eligible)
    result = dict(marked=changed,settled=settled,remaining_calls=bounded.remaining,
                  conflicts=conflicts)
    if ledger is not None:
        result['ledger_linked'] = linked
        if evidence_alerts:
            result['evidence_alerts'] = evidence_alerts
    return result


def run_nightly_demo_reflection(directory, ledger, *, day, environment,
                                extra_symbols=None):
    """Continuação explícita fora da entrada; use o MemoryLedger DEMO existente.

    O chamador noturno é dono da janela de manutenção. Não chamar na
    entrada, não abrir conexão aqui, não autorizar execução nem usar rede.
    Cada papel falha isoladamente. O pacote comum contém apenas lições
    lidas pela chave exata deste ciclo; não alimenta sinais de entrada.
    """
    from datetime import date, datetime, timezone
    from engine.agents.team import FOREX_V1_ROLE_NAMES
    from engine.data.agent_learning import (
        iter_settlement_records, texto_reflexao_demonstrada,
    )

    if environment != 'demo' or type(environment) is not str:
        raise ValueError('nightly_reflection_demo_only')
    dia = date.fromisoformat(day)
    if dia.isoformat() != day:
        raise ValueError('nightly_reflection_noncanonical_day')
    roles = {role: dict(status='sem_dados', lessons=0, errors=0)
             for role in FOREX_V1_ROLE_NAMES}
    packet = {}
    for record in iter_settlement_records(directory, conta='DEMO',
                                          extra_symbols=extra_symbols):
        if record['conta'] != 'DEMO' or record['provenance'] != 'demo_verified':
            continue
        role = record['agent']
        if role not in roles:
            continue
        state = roles[role]
        try:
            if datetime.fromtimestamp(record['settled_at'], timezone.utc).date() != dia:
                continue
            text = texto_reflexao_demonstrada(record)
            if text is None:
                continue
            key = dict(trade_id=record['operation_id'], agent=role, lesson_date=day)
            lesson_id = ledger.record_nightly_lesson(**key, text=text, environment='demo')
            row = ledger.read_nightly_lesson(**key)
            if row != (role, day, text):
                raise ValueError('nightly_reflection_readback_mismatch')
        except Exception:
            # Fronteira de falha de um papel; sem texto de exceção nos status.
            state['errors'] += 1
            state['status'] = 'degradado'
            continue
        state['lessons'] += 1
        if state['status'] != 'degradado':
            state['status'] = 'ok'
        # Visão do próprio ciclo, determinística e limitada. Sem IDs na saída.
        packet[lesson_id] = row
        if len(packet) > 32:
            del packet[max(packet)]
    shared = tuple(packet[key] for key in sorted(packet))
    status = ('degradado' if any(r['errors'] for r in roles.values()) else
              'ok' if shared else 'sem_dados')
    return dict(status=status, roles=roles, shared_context=shared)
