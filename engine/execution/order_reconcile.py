"""Classificador DIAGNOSTICO de ordens pos-crash: contratos ABERTOS no broker x
tabela orders. Funcao pura: so le estruturas e devolve relatorio. Nunca chama a
Deriv, nunca compra/vende, nunca escreve. NAO e gate operacional e nao deve ser
ligado a decisao de ordem sem revisao: a decisao final e de quem chama.

Motivo: o executor compra na Deriv e so depois grava orders. Um kill entre o buy
e o commit deixa contrato aberto sem linha.

Duas saidas separadas:
- reconciliation_consistent: banco e broker concordam, tudo validado, sessao
  e portfolio verificados. Nao diz que e seguro operar.
- safe_to_submit_new_order: consistente E nenhuma posicao aberta/pendente/em voo
  /incerta (broker ou banco). Qualquer coisa duvidosa e False.

Entrada (HIPOTESE de formato, a validar com B/C; nao testado contra Deriv real):
- db_orders: lista/tupla de dicts/Rows com id, contract_id, buy_price,
  epoch_open, duration_s, status.
- db_intents (OBRIGATORIO): lista/tupla de dicts/Rows com state e
  contract_id de TODAS as linhas de order_intents. Sem essa evidencia o
  classificador nao declara safe: intent 'intent'/'unknown'/
  'bought_unrecorded' e compra possivelmente enviada sem registro (o
  contrato pode ja ter liquidado e sumido do portfolio no restart), logo
  bloqueia mesmo com orders e portfolio vazios. Intent 'settled' sem
  linha em orders e forma legitima (boot-reconcile grava so a intent).
- portfolio: dict {account_ref, environment, as_of (epoch int), complete (True),
  contracts: lista}. Cada contrato: contract_id (int|str digitos), buy_price
  (int|float|str decimal), purchase_time (epoch int). Lista vazia so vale como
  "sem posicoes" se complete is True, a sessao confere e as_of e recente.
- expected_session: {account_ref, environment:'demo'} da sessao verificada.
ATENCAO: account_ref, environment, as_of e complete sao ALEGACOES do caller,
nao verificadas aqui; a tolerancia de preco 0.005 e fixa e sem checagem de
currency (USD assumido). Todos os tempos sao epoch UTC inteiro. Qualquer entrada invalida vira
relatorio fail-closed (contagem em malformed_*), nunca excecao nem True."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

OPEN = "open"
CLOSED_STATUSES = frozenset({"won", "lost", "sold", "error"})
KNOWN_STATUSES = CLOSED_STATUSES | {OPEN}
PRICE_TOLERANCE = Decimal("0.005")
CLOCK_SKEW_S = 60
MAX_DURATION_S = 86400


def _cid(v):
    if type(v) is int:
        return v if v > 0 else None
    if type(v) is str and v.isascii() and v.isdigit():
        n = int(v)
        return n if n > 0 else None
    return None


def _money(v):
    """Decimal finito > 0 ou None. bool/NaN/inf/lixo rejeitados."""
    try:
        if type(v) is float:
            d = Decimal(repr(v))
        elif type(v) is int:
            d = Decimal(v)
        elif type(v) is str and v.isascii() and v.strip() == v and v:
            d = Decimal(v)
        else:
            return None
    except (InvalidOperation, ValueError):
        return None
    return d if d.is_finite() and d > 0 else None


def _epoch(v, now):
    return v if type(v) is int and 0 < v <= now + CLOCK_SKEW_S else None


def _row(r):
    try:
        d = dict(r)
    except (TypeError, ValueError):
        return None
    return d if all(type(k) is str for k in d) else None


def read_orders(conn) -> list[dict]:
    """SELECT somente leitura da tabela orders."""
    cur = conn.execute(
        "SELECT id, contract_id, buy_price, epoch_open, duration_s, status FROM orders")
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def read_intents(conn) -> list[dict]:
    """SELECT somente leitura de order_intents (state + contract_id)."""
    cur = conn.execute("SELECT state, contract_id FROM order_intents")
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


INTENT_STATES = frozenset({"intent", "unknown", "bought_unrecorded", "bought",
                           "settled", "resolved_no_buy"})
UNRESOLVED_INTENT_STATES = frozenset({"intent", "unknown", "bought_unrecorded"})


def reconcile_orders(db_orders, portfolio, *, now, expected_session, db_intents,
                     grace_s: int = 120, max_portfolio_age_s: int = 30) -> dict:
    rep = {
        "unrecorded_at_broker": [], "in_flight": [],
        "closed_in_db_open_at_broker": [], "open_in_db_missing_at_broker": [],
        "pending_expected": [], "price_mismatch": [],
        "duplicate_contract_rows": [], "duplicate_broker_contracts": [],
        "open_without_contract_id": [], "unknown_status_rows": [],
        "duplicate_intent_contracts": [],
        "bought_intent_without_open_order": [],
        "terminal_intent_open_at_broker": [],
        "malformed_db_rows": 0, "malformed_broker_items": 0,
        "malformed_intent_rows": 0, "unresolved_intents": 0,
        "input_errors": [], "positions_open_at_broker": 0,
    }
    try:
        _run(rep, db_orders, portfolio, now, expected_session, db_intents,
             grace_s, max_portfolio_age_s)
    except Exception:  # fail-closed: qualquer surpresa bloqueia, sem vazar texto
        rep["input_errors"].append("unexpected_input")
    return _finish(rep)


def _run(rep, db_orders, portfolio, now, exp, db_intents, grace_s, max_age):
    if type(now) is not int or now <= 0:
        rep["input_errors"].append("bad_now"); return
    if type(grace_s) is not int or not 0 <= grace_s <= 86400 \
            or type(max_age) is not int or not 0 < max_age <= 3600:
        rep["input_errors"].append("bad_params"); return

    # sessao / portfolio
    if not (isinstance(exp, dict) and type(exp.get("account_ref")) is str
            and exp["account_ref"] and exp.get("environment") == "demo"):
        rep["input_errors"].append("bad_expected_session"); return
    if not isinstance(portfolio, dict):
        rep["input_errors"].append("bad_portfolio"); return
    if portfolio.get("environment") != "demo" \
            or portfolio.get("account_ref") != exp["account_ref"]:
        rep["input_errors"].append("session_mismatch"); return
    if portfolio.get("complete") is not True:
        rep["input_errors"].append("portfolio_incomplete")
    as_of = portfolio.get("as_of")
    if type(as_of) is not int or as_of > now + CLOCK_SKEW_S or now - as_of > max_age:
        rep["input_errors"].append("portfolio_stale_or_bad_as_of")
    contracts = portfolio.get("contracts")
    if type(contracts) not in (list, tuple):
        rep["input_errors"].append("bad_contracts"); return
    if type(db_orders) not in (list, tuple):
        rep["input_errors"].append("bad_db_orders"); return
    if type(db_intents) not in (list, tuple):
        rep["input_errors"].append("bad_db_intents"); return

    # linhas do banco
    by_cid, seen_ids, rows = {}, set(), []
    for r in db_orders:
        d = _row(r)
        oid = d.get("id") if d else None
        if d is None or type(oid) is not int or oid <= 0 or oid in seen_ids:
            rep["malformed_db_rows"] += 1; continue
        seen_ids.add(oid)
        status = d.get("status")
        if type(status) is not str or status not in KNOWN_STATUSES:
            rep["unknown_status_rows"].append(oid); continue
        cid_raw = d.get("contract_id")
        cid = _cid(cid_raw)
        # schema.sql: buy_price/epoch_open/duration_s sao NOT NULL em TODA linha
        price = _money(d.get("buy_price"))
        eo = _epoch(d.get("epoch_open"), now)
        du = d.get("duration_s")
        if (cid_raw is not None and cid is None) or price is None or eo is None \
                or type(du) is not int or not 0 < du <= MAX_DURATION_S:
            rep["malformed_db_rows"] += 1; continue
        if cid is None:
            if status == OPEN:
                rep["open_without_contract_id"].append(oid)
            elif status != "error":
                rep["malformed_db_rows"] += 1
            continue
        row = {"id": oid, "status": status, "price": price, "eo": eo, "du": du}
        rows.append(row)
        by_cid.setdefault(cid, []).append(row)
    for cid, lst in by_cid.items():
        if len(lst) > 1:
            rep["duplicate_contract_rows"].append(
                {"contract_id": cid, "order_ids": sorted(x["id"] for x in lst)})

    # contratos do broker: duplicata e conflito mesmo se igual
    broker, dup = {}, set()
    for b in contracts:
        bd = _row(b)
        cid = _cid(bd.get("contract_id")) if bd else None
        price = _money(bd.get("buy_price")) if bd else None
        pt = _epoch(bd.get("purchase_time"), now) if bd else None
        if cid is None or price is None or pt is None:
            rep["malformed_broker_items"] += 1; continue
        if cid in broker:
            dup.add(cid); continue
        broker[cid] = {"price": price, "pt": pt}
    rep["duplicate_broker_contracts"] = sorted(dup)
    rep["positions_open_at_broker"] = len(broker) + len(dup)

    for cid, bd in broker.items():
        lst = by_cid.get(cid)
        if not lst:
            recent = 0 <= now - bd["pt"] <= grace_s
            (rep["in_flight"] if recent else rep["unrecorded_at_broker"]).append(cid)
            continue
        for d in lst:
            if d["status"] != OPEN:
                rep["closed_in_db_open_at_broker"].append(
                    {"contract_id": cid, "order_id": d["id"], "db_status": d["status"]})
            if abs(bd["price"] - d["price"]) > PRICE_TOLERANCE:
                rep["price_mismatch"].append({"contract_id": cid, "order_id": d["id"]})
    for cid, lst in by_cid.items():
        if cid in broker or cid in dup:
            continue
        for d in lst:
            if d["status"] != OPEN:
                continue
            if now > d["eo"] + d["du"] + grace_s:
                rep["open_in_db_missing_at_broker"].append(d["id"])
            else:
                rep["pending_expected"].append(d["id"])

    # intents: compra possivelmente enviada sem registro bloqueia mesmo com
    # portfolio vazio (contrato pode ter liquidado durante o restart).
    intent_cids = {}
    for r in db_intents:
        d = _row(r)
        state = d.get("state") if d else None
        cid_raw = d.get("contract_id") if d else None
        cid = _cid(cid_raw)
        if d is None or state not in INTENT_STATES \
                or (cid_raw is not None and cid is None) \
                or (state == "resolved_no_buy" and cid is not None) \
                or (state == "settled" and cid is None) \
                or (state == "bought" and cid is None):
            rep["malformed_intent_rows"] += 1; continue
        if cid is not None:
            intent_cids[cid] = intent_cids.get(cid, 0) + 1
        if state in UNRESOLVED_INTENT_STATES:
            rep["unresolved_intents"] += 1
        elif state == "bought":
            lst = by_cid.get(cid, [])
            if len(lst) != 1 or lst[0]["status"] != OPEN:
                rep["bought_intent_without_open_order"].append(cid)
        elif cid is not None and (cid in broker or cid in dup):
            # settled/resolved_no_buy com contrato ainda aberto no broker
            rep["terminal_intent_open_at_broker"].append(cid)
    rep["duplicate_intent_contracts"] = sorted(
        cid for cid, n in intent_cids.items() if n > 1)


def _finish(rep):
    for k in ("unrecorded_at_broker", "in_flight", "open_in_db_missing_at_broker",
              "pending_expected", "open_without_contract_id", "unknown_status_rows",
              "bought_intent_without_open_order", "terminal_intent_open_at_broker"):
        rep[k].sort()
    diverge = ("unrecorded_at_broker", "in_flight", "closed_in_db_open_at_broker",
               "open_in_db_missing_at_broker", "price_mismatch",
               "duplicate_contract_rows", "duplicate_broker_contracts",
               "open_without_contract_id", "unknown_status_rows", "input_errors",
               "duplicate_intent_contracts", "bought_intent_without_open_order",
               "terminal_intent_open_at_broker")
    consistent = (not any(rep[k] for k in diverge)
                  and rep["malformed_db_rows"] == 0
                  and rep["malformed_broker_items"] == 0
                  and rep["malformed_intent_rows"] == 0
                  and rep["unresolved_intents"] == 0)
    rep["reconciliation_consistent"] = consistent
    rep["safe_to_submit_new_order"] = (
        consistent and rep["positions_open_at_broker"] == 0
        and not rep["pending_expected"])
    rep["counts"] = {k: (len(v) if isinstance(v, list) else v)
                     for k, v in rep.items()
                     if k not in ("counts", "reconciliation_consistent",
                                  "safe_to_submit_new_order")}
    return rep
