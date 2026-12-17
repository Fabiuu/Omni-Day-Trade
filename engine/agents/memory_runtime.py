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


def _utc_epoch(value):
    # JS/JSON compartilha inteiro exato; limite UTC evita datas não conversíveis.
    if type(value) is not int or not 0 < value <= 253402300799:
        raise ValueError('invalid_nightly_utc_epoch')
    return value


def _nightly_version_id(value):
    import re
    if type(value) is not str or re.fullmatch(r'cerebro-[a-z0-9-]{1,48}', value) is None:
        raise ValueError('invalid_nightly_version')
    return value


def _strict_fields(value, required, optional=()):
    if type(value) is not dict or not set(required) <= set(value) <= set(required) | set(optional):
        raise ValueError('invalid_nightly_fields')


def _nightly_number(value, *, low=None, high=None):
    if type(value) not in (int, float) or abs(value) > 2**53 or not math.isfinite(value):
        raise ValueError('invalid_nightly_number')
    if (low is not None and value < low) or (high is not None and value > high):
        raise ValueError('invalid_nightly_number')
    return value


def _export_nightly_proof(proof):
    if proof is None:
        return None
    _strict_fields(proof, ('data', 'status', 'nova', 'atual', 'cobertura', 'estabilidade'))
    stamp = _utc_epoch(proof['data'])
    status = proof['status']
    if status not in ('melhor', 'pior', 'empate', 'amostra_insuficiente'):
        raise ValueError('invalid_nightly_proof_status')
    coverage = _nightly_number(proof['cobertura'], low=0, high=1)
    stability = proof['estabilidade']
    if stability is not None:
        stability = _nightly_number(stability, low=0)
    arms = {}
    for key in ('nova', 'atual'):
        arm = proof[key]
        _strict_fields(arm, ('versao', 'acuracia', 'n', 'retorno_liquido_por_stake'))
        n = arm['n']
        if type(n) is not int or not 0 <= n <= 2**53:
            raise ValueError('invalid_nightly_sample_count')
        acc = arm['acuracia']
        ret = arm['retorno_liquido_por_stake']
        if acc is not None:
            _nightly_number(acc, low=0, high=1)
        if ret is not None:
            _nightly_number(ret)
        if n == 0 and (acc is not None or ret is not None):
            raise ValueError('nightly_metrics_without_observations')
        arms[key] = dict(versao=_nightly_version_id(arm['versao']), acuracia=acc, n=n,
                         retorno_liquido_por_stake=ret)
    new, current = arms['nova'], arms['atual']
    if new['n'] != current['n'] or ((coverage > 0) != (new['n'] > 0)):
        raise ValueError('nightly_proof_requires_paired_cases')
    if new['n'] == 0 and stability is not None:
        raise ValueError('nightly_stability_without_observations')
    a, b = (new['retorno_liquido_por_stake'], current['retorno_liquido_por_stake'])
    if status != 'amostra_insuficiente':
        if a is None or b is None or stability is None:
            raise ValueError('nightly_proof_missing_metrics')
        if status != ('melhor' if a > b else 'pior' if a < b else 'empate'):
            raise ValueError('nightly_proof_return_status_mismatch')
    return dict(data=stamp, status=status, cobertura=coverage, estabilidade=stability, **arms)


def _export_nightly_lessons(ledger, trade_id):
    """Allowlist de texto gerado localmente, mais estrita que redigir PII."""
    from engine.agents.team import FOREX_V1_ROLE_NAMES
    from engine.data.agent_learning import texto_reflexao_demonstrada

    if trade_id is None:
        return []
    import re
    if type(trade_id) is not str or re.fullmatch(r'op:[0-9]{1,20}', trade_id) is None:
        raise ValueError('invalid_nightly_trade_id')
    if ledger is None:
        return []
    allowed = set()
    for result in ('win', 'loss'):
        for direction in ('CALL', 'PUT'):
            for direction_vote in ('CALL', 'PUT', None):
                for kind in ('vote', 'control'):
                    allowed.add(texto_reflexao_demonstrada(dict(
                        result=result, direction=direction, agent_kind=kind,
                        vote=dict(direction=direction_vote,
                                  status='abstain' if direction_vote is None else 'available'))))
    allowed.discard(None)
    role_slots = ','.join('?' for _ in FOREX_V1_ROLE_NAMES)
    text_slots = ','.join('?' for _ in allowed)
    rows = ledger.conn.execute(
        f'SELECT agent, created_ts, lesson_text FROM nightly_lessons '
        f'WHERE trade_id = ? AND agent IN ({role_slots}) AND lesson_text IN ({text_slots}) '
        'AND typeof(created_ts) = \'integer\' AND created_ts BETWEEN 1 AND 253402300799 '
        'ORDER BY created_ts DESC, lesson_id ASC LIMIT 20',
        (trade_id, *FOREX_V1_ROLE_NAMES, *sorted(allowed)),
    )
    return [dict(agente=agent, data=stamp, texto=text) for agent, stamp, text in rows]


def build_nightly_contract(*, environment, ledger=None, trade_id=None,
                           active=None, proof=None, switch=None):
    """Contrato interno de publicação, sem mudar API, painel ou política."""
    if type(environment) is not str or environment != 'demo':
        raise ValueError('nightly_contract_demo_only')
    payload = {}
    if active is not None:
        _strict_fields(active, ('id', 'treinado_desde', 'treinado_ate', 'dados_ate'),
                       ('hash', 'versao_anterior'))
        start, end, known = (_utc_epoch(active[key]) for key in (
            'treinado_desde', 'treinado_ate', 'dados_ate'))
        if not start <= end <= known:
            raise ValueError('invalid_nightly_training_period')
        payload['cerebro_versao'] = dict(id=_nightly_version_id(active['id']),
                                       treinado_desde=start, treinado_ate=end,
                                       dados_ate=known)
    checked_proof = _export_nightly_proof(proof)
    if checked_proof is not None:
        payload['cerebro_prova'] = checked_proof
    if switch is None:
        switch = {'status': 'sem_dados'}
    _strict_fields(switch, ('status',), ('ultima_troca',))
    status = switch['status']
    if status not in ('trocou', 'sem_troca', 'rollback', 'sem_dados'):
        raise ValueError('invalid_nightly_switch_status')
    public_switch = {'status': status}
    if 'ultima_troca' in switch:
        last = switch['ultima_troca']
        _strict_fields(last, ('versao', 'data'))
        public_switch['ultima_troca'] = dict(versao=_nightly_version_id(last['versao']),
                                            data=_utc_epoch(last['data']))
    elif status in ('trocou', 'rollback'):
        raise ValueError('nightly_switch_without_history')
    payload['cerebro_troca'] = public_switch
    payload['licoes'] = _export_nightly_lessons(ledger, trade_id)
    return payload


def _nightly_features(snapshot, vote_rows):
    """Features explícitas da decisão. Rationale e payout final nunca entram."""
    from engine.agents.directional_contract import ABSTAIN_CODES, AGENT_IDS
    from engine.agents.directional_selection import DIRECAO_FOREX
    from engine.signals.indicators import INDICATOR_NAMES

    def numeric(value):
        return (float(value), 1.0) if (type(value) in (int, float) and
                abs(value) <= 1e12 and math.isfinite(value)) else (0.0, 0.0)

    def fields(value, names):
        return (x for key in names for x in numeric(value.get(key)))

    direction = snapshot.get('direction')
    regime = snapshot.get('regime')
    output = [float(direction == 'CALL'), float(direction == 'PUT'),
              *(float(regime == r) for r in ('trend', 'sideways', 'volatile'))]
    output.extend(fields(snapshot, ('payout', 'duration_s', 'granularity_s', 'close')))
    indicators = snapshot.get('indicators')
    output.extend(fields(indicators if type(indicators) is dict else {}, INDICATOR_NAMES))
    # Agenda e notícias entram só como números reportados na decisão.
    extra = snapshot.get('nightly_features')
    output.extend(fields(extra if type(extra) is dict else {}, (
        'news_age_s', 'news_count', 'calendar_minutes', 'cross_market_risk', 'spread')))
    controls = snapshot.get('role_readings')
    controls = controls if type(controls) is dict else {}
    for role in AGENT_IDS:
        vote = vote_rows.get(role, {})
        if role in DIRECAO_FOREX:
            action = vote.get('direction', vote.get('action'))
            directional = vote.get('status') == 'available' and action in ('CALL', 'PUT')
            abstains = not directional and (vote.get('status') == 'abstain' or
                                            vote.get('reason_code') in ABSTAIN_CODES)
            output.extend((float(directional and action == 'CALL'),
                           float(directional and action == 'PUT'), float(abstains),
                           float(not directional and not abstains)))
            output.extend(numeric(vote.get('confidence') if directional else None))
        else:
            reading = controls.get(role)
            reading = reading if type(reading) is dict else {}
            output.extend((float(reading.get('ok') is True), float(reading.get('ok') is False)))
            output.extend(fields(reading, ('score', 'ajuste', 'value')))
    return tuple(output)


def _nightly_demo_snapshots(ledger, *, environment, account_ref, as_of, limit,
                             start=0, decision_end=None, reject_truncated=False):
    """First recorded decision snapshots as known at the given cutoff."""
    from engine.data.forbidden_origin import is_forbidden

    if type(environment) is not str or environment != 'demo':
        raise ValueError('nightly_train_demo_only')
    if type(account_ref) is not str or not account_ref.strip():
        raise ValueError('nightly_train_requires_account')
    _utc_epoch(as_of)
    if type(limit) is not int or not 1 <= limit <= 4096:
        raise ValueError('invalid_nightly_train_limit')
    # A primeira decisão persistida e conhecida para cada operação. Replays
    # posteriores, snapshots retrodatados e correções pós-corte não vazam.
    cursor = ledger.conn.execute('''
        SELECT s.decision_id, s.operation_id, s.scope_key, s.payload, s.captured_ts, s.ingested_ts
        FROM decision_snapshots s JOIN operation_account_bindings b USING(operation_id)
        WHERE b.environment='demo' AND b.account_pseudonym=? AND b.ingested_ts<=?
          AND s.ingested_ts>? AND s.captured_ts>=? AND s.captured_ts<=? AND s.ingested_ts<=?
          AND NOT EXISTS (SELECT 1 FROM decision_snapshots x
             WHERE x.operation_id=s.operation_id AND x.ingested_ts>? AND x.ingested_ts<=?
               AND (x.captured_ts, x.ingested_ts, x.decision_id) <
                   (s.captured_ts, s.ingested_ts, s.decision_id))
        ORDER BY s.captured_ts DESC, s.decision_id ASC LIMIT ?
    ''', (ledger.account_pseudonym(account_ref), as_of, _read_cut_ts(ledger.conn),
          start, as_of if decision_end is None else min(as_of, decision_end),
          as_of, _read_cut_ts(ledger.conn), as_of, limit))
    for index, (decision_id, operation_id, scope_json, raw, captured, ingested) in enumerate(cursor, 1):
        if reject_truncated and index == limit:
            raise ValueError('nightly_observation_window_too_large')
        try:
            scope, snapshot = json.loads(scope_json), json.loads(raw)
            if (type(scope) is not dict or type(snapshot) is not dict or
                    any(scope.get(k) != v for k, v in _EXPECTED_BASE.items()) or
                    scope.get('asset_class') != 'forex' or
                    scope.get('symbol') != snapshot.get('symbol') or
                    scope.get('duration_s') != snapshot.get('duration_s') or
                    scope.get('provenance_class') not in ('demo_analysis', 'confirmed_demo_contract') or
                    snapshot.get('direction') not in ('CALL', 'PUT') or
                    snapshot.get('decided_ts') != captured or is_forbidden(snapshot)):
                continue
            yield decision_id, operation_id, captured, ingested, snapshot
        except (TypeError, ValueError, OverflowError):
            continue


def nightly_demo_training_rows(ledger, *, environment, account_ref,
                               as_of, limit=2048):
    """Amostras históricas compactas de uma conta DEMO, sem inferir outro lado."""
    from engine.agents.memory_context import MemoryContextBuilder
    from engine.data.forbidden_origin import is_forbidden

    cursor = _nightly_demo_snapshots(ledger, environment=environment,
                                    account_ref=account_ref, as_of=as_of, limit=limit)
    builder = MemoryContextBuilder(ledger, account_ref=account_ref)
    samples = []
    for decision_id, operation_id, captured, ingested, snapshot in cursor:
        try:
            outcome = builder._latest_outcome(operation_id, as_of)
            if outcome is None or type(outcome.get('won')) is not bool:
                continue
            close = outcome.get('epoch_close')
            if type(close) is not int or not 0 < captured <= ingested < close <= as_of:
                continue
            vote_rows = {}
            for agent, body in ledger.conn.execute(
                    'SELECT agent_id, vote FROM agent_votes WHERE decision_id=? AND captured_ts<=?'
                    ' ORDER BY agent_id, round_id', (decision_id, ingested)):
                value = json.loads(body)
                if type(value) is dict and not is_forbidden(value):
                    vote_rows[agent] = value
            samples.append((captured, _nightly_features(snapshot, vote_rows),
                            int(outcome['won'])))
        except (TypeError, ValueError, OverflowError):
            continue
    return tuple(reversed(samples))


def fit_nightly_demo_shadow(ledger, *, environment, account_ref, as_of):
    """Baseline local para recibos de ledger com corte temporal verificável."""
    rows = nightly_demo_training_rows(ledger, environment=environment,
                                     account_ref=account_ref, as_of=as_of)
    return _fit_nightly_shadow_rows(rows, as_of)


def _fit_nightly_shadow_rows(rows, as_of):
    """Um candidato local; sem publicar, trocar versão ou operar."""
    import hashlib
    import numpy as np

    # Duas classes é requisito do treino, NÃO limiar para promoção.
    if len({r[2] for r in rows}) < 2:
        return dict(status='sem_dados', n=len(rows))
    x = np.asarray([r[1] for r in rows], dtype=np.float64)
    y = np.asarray([r[2] for r in rows], dtype=np.float64)
    mean, scale = x.mean(axis=0), x.std(axis=0)
    scale[scale < 1e-9] = 1
    x = np.clip((x - mean) / scale, -12, 12)
    weights = np.zeros(x.shape[1], dtype=np.float64)
    bias = 0.0
    for _ in range(96):
        predicted = 1 / (1 + np.exp(-np.clip((x * weights).sum(axis=1) + bias, -30, 30)))
        residual = predicted - y
        weights -= 0.1 * ((x * residual[:, None]).mean(axis=0) + 0.02 * weights)
        bias -= 0.1 * residual.mean()
    artifact = dict(schema=1, familia='linear_logistico_local', status='sombra',
                    n=len(rows), treinado_desde=rows[0][0], treinado_ate=rows[-1][0],
                    dados_ate=as_of, coeficientes=weights.round(12).tolist(),
                    media=mean.round(12).tolist(), escala=scale.round(12).tolist(),
                    vies=round(float(bias), 12))
    body = json.dumps(artifact, allow_nan=False, sort_keys=True, separators=(',', ':'))
    digest = hashlib.sha256(body.encode()).hexdigest()
    result = dict(artifact, id=f'cerebro-{digest[:24]}', hash=digest)
    validate_nightly_shadow_artifact(result)
    return result


def validate_nightly_shadow_artifact(artifact):
    """Recusa candidato alterado/incompatível; sem uso para decisão de entrada."""
    import hashlib

    fields = ('schema', 'familia', 'status', 'n', 'treinado_desde', 'treinado_ate',
              'dados_ate', 'coeficientes', 'media', 'escala', 'vies')
    _strict_fields(artifact, (*fields, 'id', 'hash'))
    if (type(artifact['schema']) is not int or artifact['schema'] != 1 or
            artifact['familia'] != 'linear_logistico_local' or artifact['status'] != 'sombra' or
            type(artifact['n']) is not int or not 2 <= artifact['n'] <= 2048):
        raise ValueError('invalid_nightly_artifact_schema')
    start, end, cutoff = (_utc_epoch(artifact[key]) for key in (
        'treinado_desde', 'treinado_ate', 'dados_ate'))
    if not start <= end <= cutoff:
        raise ValueError('invalid_nightly_training_period')
    expected = len(_nightly_features({}, {}))
    for key in ('coeficientes', 'media', 'escala'):
        values = artifact[key]
        if type(values) is not list or len(values) != expected:
            raise ValueError('invalid_nightly_feature_shape')
        for value in values:
            _nightly_number(value, low=1e-9 if key == 'escala' else None)
    _nightly_number(artifact['vies'])
    body = json.dumps({key: artifact[key] for key in fields}, allow_nan=False,
                      sort_keys=True, separators=(',', ':'))
    digest = hashlib.sha256(body.encode()).hexdigest()
    if artifact['hash'] != digest or artifact['id'] != f'cerebro-{digest[:24]}':
        raise ValueError('invalid_nightly_artifact_digest')
    return True


def nightly_runner_demo_cases(conn, directory, *, environment, account_ref,
                              as_of, extra_symbols=None):
    """Casos DEMO verificados do runner conhecidos ate ``as_of``.

    Mesmas fontes e validacoes do treino em sombra: outbox canonica
    vinculada a conta e memoria de votos do ciclo. Cada caso expoe so
    tempos relativos ao ciclo, stake, payout, lucro observado do lado
    comprado e features; nenhum identificador interno sai daqui. O
    lado nao comprado nunca e inferido.
    """
    from decimal import Decimal, InvalidOperation
    import hashlib
    import re

    from engine.agents.directional_contract import AGENT_IDS
    from engine.agents.directional_selection import DIRECAO_FOREX
    from engine.storage.forex_agent_settlement_json import load_agent_settlement
    from engine.data.forbidden_origin import is_forbidden

    if type(environment) is not str or environment != 'demo':
        raise ValueError('nightly_train_demo_only')
    if type(account_ref) is not str or re.fullmatch(r'dot-[a-f0-9]{32}', account_ref) is None:
        raise ValueError('nightly_train_requires_account')
    start = _utc_epoch(as_of)
    verified = {}
    try:
        items = conn.execute('''
            SELECT o.contract_id,o.settlement_digest,o.payload,i.settle_profit,i.settle_status,
                   i.settle_epoch,d.id,d.signal_id,d.direction,d.payout,d.duration_s,
                   d.stake,s.symbol,s.epoch,o.intent_key
            FROM forex_demo_terminal_outbox o JOIN order_intents i ON i.idempotency_key=o.intent_key
            JOIN decisions d ON d.id=i.decision_id JOIN signals s ON s.id=d.signal_id
            WHERE i.state='settled' AND i.contract_id=o.contract_id
              AND i.settle_digest=o.settlement_digest AND d.conta='DEMO' AND s.conta='DEMO'
              AND d.approved=1 AND d.duration_s=900 AND i.settle_epoch<=? AND s.id>?
              AND i.scope=(?||':forex:'||s.symbol)
            ORDER BY i.settle_epoch DESC,o.contract_id ASC LIMIT 2048
        ''', (start, read_cut_signal_id(conn), account_ref)).fetchall()
    except sqlite3.OperationalError as exc:
        if 'no such table' in str(exc):
            return ()
        raise
    for cid, digest, data, profit, status, closed, did, sid, direction, payout, duration, stake, sym, decided, key in items:
        try:
            row = json.loads(data)
            st = row['settlement']
            content = json.dumps(st, sort_keys=True, separators=(',', ':'), allow_nan=False)
            if (row['environment'] != 'demo' or row['settlement_digest'] != digest or
                    hashlib.sha256(content.encode()).hexdigest() != digest or
                    (row['intent_key'], row['decision_id'], row['signal_id']) != (key, did, sid) or
                    (row['symbol'], row['direction']) != (sym, direction) or
                    (st['contract_id'], st['account_ref'], st['sell_time']) != (cid, account_ref, closed) or
                    st['status'] != {'won': 'WIN', 'lost': 'LOSS'}.get(status) or
                    st['source'] not in ('Deriv_profit_table', 'Deriv_proposal_open_contract') or
                    not 0 < decided <= st['purchase_time'] < closed <= start or
                    direction not in ('CALL', 'PUT') or re.fullmatch(r'frx[A-Z]{6}', sym) is None or
                    Decimal(st['buy_price']) != Decimal(str(stake)) or
                    Decimal(st['profit']) != Decimal(profit)):
                continue
            verified[cid] = (status, decided, direction, sym, closed, Decimal(profit),
                             payout, duration, stake)
        except (AttributeError, KeyError, TypeError, ValueError, InvalidOperation):
            continue
    rows = []
    for cid, (status, decided, direction, sym, closed, profit, payout, duration, stake) in verified.items():
        records = {}
        for role in AGENT_IDS:
            try:
                record = load_agent_settlement(directory, memory_id=f'op:{cid}:{role}',
                                               conta='DEMO', extra_symbols=extra_symbols)
            except (OSError, ValueError):
                break
            if record is None:
                continue
            if (is_forbidden(record) or record.get('troca_payout') is not None or
                    not record['cycle_id'].startswith(sym + ':') or
                    (record['result'], record['decided_at'], record['direction'], record['symbol'],
                     record['settled_at'], Decimal(str(record['profit']))) !=
                    ({'won': 'win', 'lost': 'loss'}[status], decided, direction, sym, closed, profit)):
                break
            records[role] = record
        else:
            if not records or len({r['cycle_id'] for r in records.values()}) != 1:
                continue
            snapshots = {(r.get('regime'), json.dumps(r.get('indicators'), sort_keys=True))
                         for r in records.values() if r['agent_kind'] == 'vote'}
            if len(snapshots) > 1:
                continue
            if not snapshots:
                snapshots = {(None, 'null')}
            regime, ind = next(iter(snapshots))
            snapshot = dict(direction=direction, payout=payout, duration_s=duration,
                            regime=regime, indicators=json.loads(ind), role_readings={})
            votes = {}
            for role, record in records.items():
                if role in DIRECAO_FOREX and record['agent_kind'] == 'vote':
                    votes[role] = record['vote']
                elif role not in DIRECAO_FOREX and record['agent_kind'] == 'control':
                    snapshot['role_readings'][role] = record['control']
                elif role not in DIRECAO_FOREX and record['agent_kind'] == 'vote':
                    # Raiden em export legado: somente telemetria, nunca direção.
                    snapshot['role_readings'][role] = record['vote'].get('reason_detail')
            rows.append((decided, cid, dict(
                decided=decided, expires=closed, known=closed,
                stake=float(stake), payout=float(payout),
                profit=float(profit), won=status == 'won',
                features=_nightly_features(snapshot, votes))))
    return tuple(case for _decided, _cid, case in sorted(rows))


def fit_nightly_runner_demo_shadow(conn, directory, *, environment, account_ref,
                                   clock=None, extra_symbols=None):
    """Treina só no instante da leitura; nunca atribui hora histórica ao rótulo.

    Fontes existentes: outbox canônica e memória formada a partir do export de
    votos do ciclo vinculado. Este recorte é para treino atual em sombra, não
    fornece amostra para replay walk-forward (chegada histórica desconhecida).
    """
    import time

    now = clock or time.time
    start = _utc_epoch(int(now()))
    cases = nightly_runner_demo_cases(
        conn, directory, environment=environment, account_ref=account_ref,
        as_of=start, extra_symbols=extra_symbols)
    rows = [(case['decided'], case['features'], int(case['won']))
            for case in cases]
    return _fit_nightly_shadow_rows(sorted(rows), max(start, _utc_epoch(int(now()))))


def normalize_nightly_demo_weight_proposal(proposed, *, environment):
    """Contract for a supplied proposal; no producer or live consumer."""
    from decimal import Decimal

    from engine.agents.directional_contract import AGENT_IDS
    from engine.agents.directional_selection import _weights

    if type(environment) is not str or environment != 'demo':
        raise ValueError('nightly_weights_demo_only')
    floor = Decimal('0.90')
    validated = _weights(proposed, profile='forex_v1')
    return tuple((agent, format(max(weight, floor), '.12f'))
                 for agent, weight in zip(AGENT_IDS, validated))


def build_nightly_shadow_report(*, environment, active, active_weights, proof=None):
    """Build an inert DEMO report; no result can swap runtime hold state here."""
    if type(environment) is not str or environment != 'demo':
        raise ValueError('nightly_shadow_demo_only')
    checked = _export_nightly_proof(proof)
    if checked is not None and (type(active) is not dict or
                                checked['atual']['versao'] != active.get('id') or
                                checked['nova']['versao'] == checked['atual']['versao']):
        checked = None
    report = build_nightly_contract(environment=environment, active=active, proof=checked,
        switch={'status': 'sem_troca' if checked else 'sem_dados'})
    return {'report': report, 'active_weights': active_weights}


def nightly_ledger_observations(ledger, *, environment, account_ref, start, end, as_of):
    """Project one broker-observed direction per scoped decision; no backfill."""
    from engine.agents.memory_context import MemoryContextBuilder

    for stamp in (start, end, as_of):
        _utc_epoch(stamp)
    if not start < end <= as_of:
        raise ValueError('invalid_nightly_observation_window')
    cursor = _nightly_demo_snapshots(ledger, environment=environment,
        account_ref=account_ref, as_of=as_of, limit=4096, start=start, decision_end=end-1,
        reject_truncated=True)
    builder = MemoryContextBuilder(ledger, account_ref=account_ref)
    rows = []
    for _did, op, decided, captured, snapshot in cursor:
        duration = snapshot.get('duration_s')
        if not start <= decided < end or type(duration) is not int or duration <= 0:
            continue
        expires = decided + duration
        row = dict(case=op, decided=decided, expires=expires, known=None,
                   stake=None, observed={})
        rows.append(row)
        out = builder._latest_outcome(op, as_of, with_receipt=True)
        if out is None or not decided <= captured < expires:
            continue
        stake, payout, profit = (out.get(key) for key in ('amount', 'payout', 'profit'))
        if (any(type(v) not in (int, float) or abs(v) > 10**12 or not math.isfinite(v)
                for v in (stake, payout, profit)) or not 0 < stake < payout
                or out.get('epoch_close') != expires or not expires <= out['known_at'] <= as_of):
            continue
        side = out.get('purchased_direction')
        if side not in ('CALL', 'PUT') or side != snapshot['direction'] or type(out.get('won')) is not bool:
            continue
        expected = payout - stake if out['won'] else -stake
        if not math.isclose(profit, expected, rel_tol=0, abs_tol=1e-8):
            continue
        row.update(known=out['known_at'], stake=stake,
                   observed={side: profit})
    return tuple(reversed(rows))


def evaluate_nightly_ledger_walk_forward(ledger, *, environment, account_ref,
        windows, embargo_s, min_paired, min_coverage):
    """Join precomputed shadow/current choices to known ledger receipts.

    Choices are supplied by the offline evaluator. Inputs do not grant the
    caller authority to promote, write a version or apply recommendations.
    """
    from engine.application.forex_demo_anti_overfitting import compare_nightly_demo_walk_forward

    if type(environment) is not str or environment != 'demo':
        raise ValueError('nightly_proof_demo_only')
    if type(windows) not in (list, tuple) or not 2 <= len(windows) <= 16:
        raise ValueError('invalid_nightly_proof_windows')
    verified = []
    for window in windows:
        _strict_fields(window, ('trained_through', 'test_start', 'test_end', 'as_of', 'choices'))
        choices = window['choices']
        if type(choices) is not dict or len(choices) > 4096:
            raise ValueError('invalid_nightly_policy_choices')
        rows = nightly_ledger_observations(ledger, environment=environment,
            account_ref=account_ref, start=window['test_start'], end=window['test_end'],
            as_of=window['as_of'])
        cases = []
        for row in rows:
            chosen = choices.get(row['case'])
            if chosen is not None and (type(chosen) is not tuple or len(chosen) != 2 or
                    any(type(side) is not str or side not in ('CALL', 'PUT') for side in chosen)):
                raise ValueError('invalid_nightly_policy_choice')
            candidate, current = chosen if chosen is not None else (None, None)
            cases.append(dict(row, candidate=candidate, current=current))
        verified.append({**{key: window[key] for key in (
            'trained_through','test_start','test_end','as_of')}, 'cases': cases})
    return compare_nightly_demo_walk_forward(verified, environment=environment,
        embargo_s=embargo_s, min_paired=min_paired, min_coverage=min_coverage)


# Ciclo noturno completo (item 1 da etapa de automacao; contrato da
# issue 342): agenda local, reflexao, treino do candidato, prova
# walk-forward contra a versao ativa e troca automatica somente se a
# prova vencer pelo criterio explicito abaixo. Sem LLM, sem rede, sem
# servico pago: modelo linear local ja existente neste modulo, DEMO.
NIGHTLY_HORA_LOCAL = (2, 30)
NIGHTLY_PESO_MINIMO = 0.90
NIGHTLY_MIN_CASOS_PROVA = 20
NIGHTLY_MIN_COBERTURA_PROVA = 0.5
NIGHTLY_MARGEM_TROCA = 0.005
NIGHTLY_EMBARGO_S = 900
NIGHTLY_JANELAS_PROVA = 3
NIGHTLY_ESTADO_ARQUIVO = 'cerebro_estado.json'
NIGHTLY_CONTRATO_ARQUIVO = 'cerebro_nocturno.json'
NIGHTLY_AUDITORIA_ARQUIVO = 'cerebro_auditoria.jsonl'


def _nightly_tz():
    from datetime import timedelta, timezone
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo('America/Sao_Paulo')
    except Exception:
        return timezone(timedelta(hours=-3))


def nightly_local_date(now_epoch):
    """Data local (America/Sao_Paulo) do instante, em ISO."""
    from datetime import datetime
    return datetime.fromtimestamp(_utc_epoch(now_epoch),
                                  _nightly_tz()).date().isoformat()


def nightly_due(now_epoch, last_run_date):
    """Vencido quando ja passou da hora local e ainda nao rodou na data.

    Lancamento depois da hora no mesmo dia executa em atraso (catch-up
    uma vez); dia inteiro perdido nao acumula execucoes: a proxima data
    roda uma vez, com o historico inteiro disponivel.
    """
    from datetime import datetime
    agora = datetime.fromtimestamp(_utc_epoch(now_epoch), _nightly_tz())
    if last_run_date == agora.date().isoformat():
        return False
    return (agora.hour, agora.minute) >= NIGHTLY_HORA_LOCAL


def nightly_next_run(now_epoch):
    """Proximo instante agendado (hora local) estritamente apos agora."""
    from datetime import datetime, time, timedelta
    tz = _nightly_tz()
    agora = datetime.fromtimestamp(_utc_epoch(now_epoch), tz)
    alvo = datetime.combine(agora.date(), time(*NIGHTLY_HORA_LOCAL), tz)
    if alvo <= agora:
        alvo += timedelta(days=1)
    return int(alvo.timestamp())


def nightly_account_ref(pin):
    """Referencia pseudonima da conta DEMO, mesma derivacao do runner.

    O valor nunca e gravado no estado, na auditoria ou em log; serve so
    para vincular a leitura da outbox a conta da sessao.
    """
    import hashlib
    import hmac
    if type(pin) is not str or not pin:
        raise ValueError('nightly_requires_pin')
    local_key = hmac.new(b'omnidayt-demo-local-key-v1',
                         ('deriv:demo:' + pin).encode(),
                         hashlib.sha256).digest()
    return 'dot-' + hmac.new(local_key, ('deriv:demo:' + pin).encode(),
                             hashlib.sha256).hexdigest()[:32]


def nightly_predict_prob(artifact, features):
    """Probabilidade de vitoria do lado comprado segundo o artefato."""
    validate_nightly_shadow_artifact(artifact)
    if len(features) != len(artifact['coeficientes']):
        raise ValueError('invalid_nightly_feature_shape')
    z = artifact['vies']
    for coef, media, escala, valor in zip(
            artifact['coeficientes'], artifact['media'],
            artifact['escala'], features):
        if type(valor) not in (int, float) or not math.isfinite(valor):
            raise ValueError('invalid_nightly_feature_value')
        z += coef * max(-12.0, min(12.0, (valor - media) / escala))
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, z))))


def nightly_weights_from_artifact(artifact, *, environment):
    """Pesos por papel derivados dos coeficientes do cerebro ativo.

    Papeis de direcao somam os coeficientes de voto CALL, voto PUT e
    confianca; papeis de controle somam leitura ok (menos nao-ok) e os
    escores numericos. O peso e 1 + 0,5*tanh(soma), sempre com o piso
    de 0,90: nenhum papel perde voz e nada trava por taxa de acerto.
    """
    from engine.agents.directional_contract import AGENT_IDS
    from engine.agents.directional_selection import DIRECAO_FOREX
    from engine.signals.indicators import INDICATOR_NAMES

    validate_nightly_shadow_artifact(artifact)
    coef = artifact['coeficientes']
    # Cabecalho de _nightly_features: direcao/regime, campos da decisao,
    # indicadores (valor+presenca) e contexto numerico (valor+presenca).
    offset = 5 + 4 + 2 * len(INDICATOR_NAMES) + 10
    proposed = []
    for role in AGENT_IDS:
        if role in DIRECAO_FOREX:
            score = coef[offset] + coef[offset + 1] + coef[offset + 4]
            offset += 6
        else:
            score = (coef[offset] - coef[offset + 1] + coef[offset + 2]
                     + coef[offset + 4] + coef[offset + 6])
            offset += 8
        weight = 1.0 + 0.5 * math.tanh(score)
        proposed.append((role, format(min(2.0, max(0.5, weight)), '.12f')))
    return normalize_nightly_demo_weight_proposal(
        tuple(proposed), environment=environment)


def apply_nightly_weight_floor(weights, *, environment):
    """Piso de 0,90 no peso final, depois de todas as rotas de peso."""
    from decimal import Decimal
    from engine.agents.directional_contract import AGENT_IDS
    from engine.agents.directional_selection import _weights

    if type(environment) is not str or environment != 'demo':
        raise ValueError('nightly_weights_demo_only')
    floor, cap = Decimal('0.90'), Decimal('2')
    validated = _weights(weights, profile='forex_v1')
    return tuple((agent, format(min(cap, max(floor, weight)), '.12f'))
                 for agent, weight in zip(AGENT_IDS, validated))


def compose_nightly_brain_weights(base_weights, brain_weights, *,
                                  environment):
    """Compoe o peso do cerebro sobre o peso base, com piso de 0,90."""
    from decimal import Decimal
    from engine.agents.directional_contract import AGENT_IDS
    from engine.agents.directional_selection import _weights

    if type(environment) is not str or environment != 'demo':
        raise ValueError('nightly_weights_demo_only')
    base = _weights(base_weights, profile='forex_v1')
    brain = _weights(brain_weights, profile='forex_v1')
    floor, cap = Decimal('0.90'), Decimal('2')
    return tuple(
        (agent, format(min(cap, max(floor, b * c)), '.12f'))
        for agent, b, c in zip(AGENT_IDS, base, brain))


def _nightly_case_ok(case, feature_len):
    if type(case) is not dict:
        return False
    decided, known = case.get('decided'), case.get('known')
    stake, payout, profit = (case.get(k) for k in ('stake', 'payout', 'profit'))
    features = case.get('features')
    return (
        type(decided) is int and type(known) is int
        and 0 < decided < known
        and type(case.get('won')) is bool
        and all(type(v) in (int, float) and math.isfinite(v)
                for v in (stake, payout, profit))
        and stake > 0 and payout > 1 and profit >= -stake
        and type(features) is tuple and len(features) == feature_len
        and all(type(v) in (int, float) and math.isfinite(v)
                for v in features))


def prove_nightly_walk_forward(cases, *, environment, active_artifact,
                               candidate_artifact, as_of,
                               min_paired=NIGHTLY_MIN_CASOS_PROVA,
                               min_coverage=NIGHTLY_MIN_COBERTURA_PROVA,
                               margin=NIGHTLY_MARGEM_TROCA,
                               embargo_s=NIGHTLY_EMBARGO_S,
                               folds=NIGHTLY_JANELAS_PROVA):
    """Prova walk-forward do candidato contra a versao ativa.

    Criterio explicito de troca, sem excecao: nos mesmos casos de teste
    (decididos depois do corte de dados da versao ativa, conhecidos ate
    ``as_of``), divididos em janelas cronologicas disjuntas, o candidato
    de cada janela e retreinado so com casos conhecidos ate o inicio da
    janela menos o embargo. Cada politica e um porteiro sobre o lado
    comprado observado: aceita quando a probabilidade prevista atinge o
    breakeven do payout (1/payout) e abstem caso contrario; retorno por
    stake e o lucro observado/stake ao aceitar e zero ao abster. Sem
    versao ativa, a referencia e aceitar tudo (comportamento vigente).
    Troca somente com amostra e cobertura minimas e retorno medio do
    candidato acima do atual por mais que ``margin``; qualquer duvida
    mantem a versao ativa e a proxima noite tenta de novo. O lado nao
    comprado nunca e inferido.
    """
    if type(environment) is not str or environment != 'demo':
        raise ValueError('nightly_proof_demo_only')
    _utc_epoch(as_of)
    validate_nightly_shadow_artifact(candidate_artifact)
    if active_artifact is not None:
        validate_nightly_shadow_artifact(active_artifact)
        if active_artifact['id'] == candidate_artifact['id']:
            raise ValueError('nightly_proof_same_version')
    if (type(min_paired) is not int or min_paired < 1
            or type(min_coverage) not in (int, float)
            or not 0 < min_coverage <= 1
            or type(margin) not in (int, float) or margin < 0
            or type(embargo_s) is not int or embargo_s < 0
            or type(folds) is not int or not 2 <= folds <= 8):
        raise ValueError('invalid_nightly_proof_criterion')
    feature_len = len(candidate_artifact['coeficientes'])
    known_cases = sorted(
        (case for case in cases
         if _nightly_case_ok(case, feature_len) and case['known'] <= as_of),
        key=lambda case: (case['decided'], case['known']))
    cutoff = active_artifact['dados_ate'] if active_artifact else 0
    eligible = [case for case in known_cases if case['decided'] > cutoff]
    chunks = [eligible[i * len(eligible) // folds:
                        (i + 1) * len(eligible) // folds]
              for i in range(folds)]
    measured = []
    fold_deltas = []
    for chunk in chunks:
        if not chunk:
            continue
        test_start = chunk[0]['decided']
        train_rows = [(case['decided'], case['features'], int(case['won']))
                      for case in known_cases
                      if case['known'] <= test_start - embargo_s
                      and case['decided'] < test_start - embargo_s]
        fold_model = _fit_nightly_shadow_rows(
            train_rows, max(test_start - embargo_s, 1))
        if fold_model.get('status') != 'sombra':
            continue
        fold_pairs = []
        for case in chunk:
            breakeven = 1.0 / case['payout']
            new_accept = (nightly_predict_prob(fold_model, case['features'])
                          >= breakeven)
            if active_artifact is None:
                current_accept = True
            else:
                current_accept = (
                    nightly_predict_prob(active_artifact, case['features'])
                    >= breakeven)
            ret = case['profit'] / case['stake']
            fold_pairs.append((
                ret if new_accept else 0.0,
                ret if current_accept else 0.0,
                new_accept == case['won'],
                current_accept == case['won']))
        measured.extend(fold_pairs)
        fold_deltas.append(
            math.fsum(p[0] - p[1] for p in fold_pairs) / len(fold_pairs))
    n = len(measured)
    coverage = n / len(eligible) if eligible else 0.0
    new_return = math.fsum(p[0] for p in measured) / n if n else None
    current_return = math.fsum(p[1] for p in measured) / n if n else None
    stability = (max(fold_deltas) - min(fold_deltas)
                 if len(fold_deltas) >= 2 else None)
    if n < min_paired or coverage < min_coverage or len(fold_deltas) < 2:
        status, troca, motivo = 'amostra_insuficiente', False, 'amostra_insuficiente'
    elif new_return > current_return + margin:
        status, troca, motivo = 'melhor', True, 'retorno_acima_da_margem'
    elif new_return > current_return:
        status, troca, motivo = 'melhor', False, 'margem_insuficiente'
    elif new_return < current_return:
        status, troca, motivo = 'pior', False, 'retorno_abaixo_do_atual'
    else:
        status, troca, motivo = 'empate', False, 'empate'
    proof = dict(
        data=as_of, status=status, cobertura=coverage,
        estabilidade=stability,
        nova=dict(versao=candidate_artifact['id'],
                  acuracia=(math.fsum(p[2] for p in measured) / n
                            if n else None),
                  n=n, retorno_liquido_por_stake=new_return),
        atual=dict(versao=(active_artifact['id'] if active_artifact
                           else 'cerebro-base'),
                   acuracia=(math.fsum(p[3] for p in measured) / n
                             if n else None),
                   n=n, retorno_liquido_por_stake=current_return))
    _export_nightly_proof(proof)
    return dict(proof=proof, troca=troca, motivo=motivo, n=n,
                cobertura=coverage, estabilidade=stability,
                janelas_validas=len(fold_deltas),
                retorno_nova=new_return, retorno_atual=current_return)


def _nightly_estado_path(work_root):
    from pathlib import Path
    return Path(work_root) / NIGHTLY_ESTADO_ARQUIVO


def _load_nightly_estado(work_root):
    """(estado, erro): ausente = estado inicial; deformado = erro."""
    path = _nightly_estado_path(work_root)
    if not path.is_file():
        return dict(schema=1, active=None, pesos=None, proof=None,
                    switch={'status': 'sem_dados'}, ultima_troca=None,
                    ultima_execucao_data=None, ultima_execucao_ts=None), None
    try:
        estado = json.loads(path.read_text(encoding='utf-8'))
        _strict_fields(estado, ('schema', 'active', 'pesos', 'proof',
                                'switch', 'ultima_troca',
                                'ultima_execucao_data',
                                'ultima_execucao_ts'))
        if estado['schema'] != 1:
            raise ValueError('invalid_nightly_estado_schema')
        if estado['active'] is not None:
            validate_nightly_shadow_artifact(estado['active'])
        if estado['proof'] is not None:
            _export_nightly_proof(estado['proof'])
        build_nightly_contract(
            environment='demo',
            active=(dict(id=estado['active']['id'],
                         treinado_desde=estado['active']['treinado_desde'],
                         treinado_ate=estado['active']['treinado_ate'],
                         dados_ate=estado['active']['dados_ate'])
                    if estado['active'] else None),
            proof=estado['proof'], switch=estado['switch'])
        return estado, None
    except Exception as exc:
        return None, type(exc).__name__


def nightly_last_run_date(work_root):
    estado, erro = _load_nightly_estado(work_root)
    if erro or estado is None:
        return None
    value = estado.get('ultima_execucao_data')
    return value if type(value) is str else None


def load_nightly_active_weights(work_root, *, environment):
    """Pesos da versao ativa para o runner; None sem versao valida.

    Fail-closed: estado deformado, artefato invalido ou pesos gravados
    divergentes dos derivados do artefato devolvem None e o runner usa
    a rota de pesos vigente, sem inventar peso do cerebro.
    """
    if type(environment) is not str or environment != 'demo':
        raise ValueError('nightly_weights_demo_only')
    estado, erro = _load_nightly_estado(work_root)
    if erro or estado is None or estado['active'] is None:
        return None
    try:
        derived = nightly_weights_from_artifact(
            estado['active'], environment=environment)
    except Exception:
        return None
    stored = estado.get('pesos')
    if stored is not None and [list(pair) for pair in derived] != stored:
        return None
    return derived


def _write_nightly_json_atomic(path, payload):
    import os
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(payload, allow_nan=False, sort_keys=True),
                   encoding='utf-8')
    os.replace(tmp, path)


def _append_nightly_audit(work_root, record):
    from pathlib import Path
    path = Path(work_root) / NIGHTLY_AUDITORIA_ARQUIVO
    with path.open('a', encoding='utf-8') as handle:
        handle.write(json.dumps(record, allow_nan=False, sort_keys=True)
                     + '\n')


def run_nightly_cycle(work_root, db_path, *, environment, account_ref,
                      now_epoch, extra_symbols=None, force=False):
    """Uma execucao completa do ciclo: reflexao, treino, prova e troca.

    Roda entre episodios, sem rede e sem LLM. Idempotente por data
    local salvo ``force``. Falha de reflexao degrada o registro sem
    bloquear treino/prova; estado deformado ou leitura de casos com
    erro nao troca nada e fica auditado para a proxima noite. O estado
    interno guarda artefato ativo e pesos; o arquivo de contrato da
    issue 342 alimenta o painel pelo relay; a auditoria append-only
    registra cada execucao sem identificador de conta ou contrato.
    """
    from datetime import datetime, timedelta, timezone
    from pathlib import Path
    from engine.agents.memory_ledger import MemoryLedger

    if type(environment) is not str or environment != 'demo':
        raise ValueError('nightly_cycle_demo_only')
    now = _utc_epoch(now_epoch)
    work = Path(work_root)
    hoje = nightly_local_date(now)
    estado, erro = _load_nightly_estado(work)
    base_audit = dict(data_local=hoje, ts=now, ambiente='demo')
    if erro:
        record = dict(base_audit, status='erro_estado', troca=False,
                      motivo=erro)
        _append_nightly_audit(work, record)
        return record
    if not force and estado['ultima_execucao_data'] == hoje:
        return dict(base_audit, status='ja_executado', troca=False,
                    motivo='ja_executado_na_data')
    agents_dir = work / 'agents-memory'
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    try:
        # Reflexao do dia UTC anterior: a mesma semantica de data da
        # funcao de reflexao existente (settled_at em UTC).
        ontem = (datetime.fromtimestamp(now, timezone.utc).date()
                 - timedelta(days=1)).isoformat()
        try:
            reflection = run_nightly_demo_reflection(
                agents_dir, MemoryLedger(conn), day=ontem,
                environment='demo', extra_symbols=extra_symbols)
            reflexao = dict(
                status=reflection['status'],
                licoes=sum(role['lessons']
                           for role in reflection['roles'].values()),
                erros=sum(role['errors']
                          for role in reflection['roles'].values()))
        except Exception as exc:
            reflexao = dict(status='erro', licoes=0, erros=1,
                            erro=type(exc).__name__)
        # Consolidacao diaria da memoria (issue 342): ligada de fabrica
        # junto do ciclo, sem opt-in. Derivacao descritiva por escopo do
        # dia UTC anterior, lida depois pelo pacote de contexto; nunca
        # gate por taxa de acerto e nunca entrada de peso (piso intacto).
        # Falha degrada o registro, sem bloquear treino/prova/troca.
        try:
            from engine.agents.memory_consolidation import (
                consolidate_day_scopes)
            inicio_ontem = int(datetime.fromisoformat(ontem).replace(
                tzinfo=timezone.utc).timestamp())
            consolidacao = consolidate_day_scopes(
                MemoryLedger(conn), period_start=inicio_ontem,
                cutoff_ts=now, account_ref=account_ref)
        except Exception as exc:
            consolidacao = dict(status='erro', escopos=0, criadas=0,
                                existentes=0, erros=1, truncados=0,
                                erro=type(exc).__name__)
        # Capacidade, arquivo mensal e indice da memoria (lote C):
        # ligados de fabrica junto do ciclo, sem opt-in. Arquiva so o
        # mes UTC anterior completo (copia com checksum, nunca apaga
        # raw; reexecucao identica e idempotente), constroi ou verifica
        # o indice sidecar desse arquivo e mede capacidade/telemetria.
        # So leitura e copia local: sem rede, sem ordem, sem entrada de
        # peso. Falha degrada o registro, sem bloquear treino/prova.
        # Resumo auditado sem caminho, id ou hash.
        try:
            from engine.agents.memory_archive_index import (
                build_archive_index, verify_archive_index)
            from engine.agents.memory_capacity import (
                archive_month, measure_capacity, recover_archive_dir,
                telemetry)
            ledger = MemoryLedger(conn, clock=lambda: now)
            ref = datetime.fromtimestamp(now, timezone.utc)
            mes = (f'{ref.year - (ref.month == 1):04d}-'
                   f'{12 if ref.month == 1 else ref.month - 1:02d}')
            destino = str(agents_dir / 'memory-archive')
            recuperacao = recover_archive_dir(destino)
            arquivo = archive_month(ledger, mes, destino)
            indice = build_archive_index(ledger, arquivo['archive_id'])
            verificacao = (indice['verify']
                           if indice.get('reason') == 'index_exists'
                           else verify_archive_index(
                               ledger, arquivo['archive_id']))
            capacidade = measure_capacity(ledger)
            telemetria = telemetry(ledger, db_dir=str(work))
            indice_ok = bool(verificacao.get('ok'))
            memoria = dict(
                status='ok' if indice_ok else 'degradado', mes=mes,
                linhas=arquivo['rows'], indice_ok=indice_ok,
                indice_novo=bool(indice.get('built')),
                operacoes=capacidade['operations'],
                projecao_bytes=capacidade['projection_bytes_estimate'],
                decisoes=telemetria['decisions'],
                disco_baixo=telemetria['disk_low'],
                recuperados=len(recuperacao['removed_part']),
                corrompidos=len(recuperacao['corrupt']))
        except Exception as exc:
            memoria = dict(status='erro', mes=None, linhas=0,
                           indice_ok=False, indice_novo=False, operacoes=0,
                           projecao_bytes=None, decisoes=0,
                           disco_baixo=None, recuperados=0, corrompidos=0,
                           erro=type(exc).__name__)
        try:
            cases = nightly_runner_demo_cases(
                conn, agents_dir, environment='demo',
                account_ref=account_ref, as_of=now,
                extra_symbols=extra_symbols)
        except Exception as exc:
            record = dict(base_audit, status='erro_casos', troca=False,
                          motivo=type(exc).__name__, reflexao=reflexao,
                          consolidacao=consolidacao, memoria=memoria)
            _append_nightly_audit(work, record)
            return record
    finally:
        conn.close()
    active = estado['active']
    candidate = _fit_nightly_shadow_rows(
        [(case['decided'], case['features'], int(case['won']))
         for case in cases], now)
    proof = None
    prova_resumo = None
    troca = False
    if candidate.get('status') != 'sombra':
        motivo = 'sem_dados_treino'
        candidate_id = None
    elif active is not None and candidate['id'] == active['id']:
        motivo = 'candidato_igual_ativa'
        candidate_id = candidate['id']
    else:
        result = prove_nightly_walk_forward(
            cases, environment='demo', active_artifact=active,
            candidate_artifact=candidate, as_of=now)
        proof = result['proof']
        troca = result['troca']
        motivo = result['motivo']
        candidate_id = candidate['id']
        prova_resumo = dict(status=proof['status'], n=result['n'],
                            cobertura=result['cobertura'],
                            estabilidade=result['estabilidade'],
                            retorno_nova=result['retorno_nova'],
                            retorno_atual=result['retorno_atual'])
    new_active = candidate if troca else active
    ultima_troca = (dict(versao=candidate['id'], data=now) if troca
                    else estado['ultima_troca'])
    switch = dict(status=('trocou' if troca else
                          'sem_troca' if new_active else 'sem_dados'))
    if ultima_troca is not None:
        switch['ultima_troca'] = ultima_troca
    kept_proof = proof if proof is not None else estado['proof']
    weights = (nightly_weights_from_artifact(new_active, environment='demo')
               if new_active else None)
    new_estado = dict(
        schema=1, active=new_active,
        pesos=[list(pair) for pair in weights] if weights else None,
        proof=kept_proof, switch=switch, ultima_troca=ultima_troca,
        ultima_execucao_data=hoje, ultima_execucao_ts=now)
    if new_active:
        contrato = dict(
            active=dict(id=new_active['id'],
                        treinado_desde=new_active['treinado_desde'],
                        treinado_ate=new_active['treinado_ate'],
                        dados_ate=new_active['dados_ate'],
                        hash=new_active['hash']),
            switch=switch)
        if kept_proof is not None:
            contrato['proof'] = kept_proof
        if troca and active is not None:
            contrato['active']['versao_anterior'] = active['id']
        build_nightly_contract(environment='demo',
                               active=contrato['active'],
                               proof=contrato.get('proof'),
                               switch=switch)
        _write_nightly_json_atomic(work / NIGHTLY_CONTRATO_ARQUIVO, contrato)
    _write_nightly_json_atomic(_nightly_estado_path(work), new_estado)
    record = dict(
        base_audit,
        status=('trocou' if troca else
                'sem_troca' if new_active else 'sem_dados'),
        troca=troca, motivo=motivo, reflexao=reflexao,
        consolidacao=consolidacao, memoria=memoria,
        n_casos=len(cases), candidato=candidate_id,
        ativa=new_active['id'] if new_active else None,
        prova=prova_resumo,
        peso_minimo=(min(float(weight) for _agent, weight in weights)
                     if weights else None))
    _append_nightly_audit(work, record)
    return record
