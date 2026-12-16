import sqlite3
from engine.execution.order_reconcile import read_orders, reconcile_orders

NOW = 1_800_000_000
EXP = {"account_ref": "acc1", "environment": "demo"}


def o(i, cid, *, price=10.0, eo=NOW - 10, du=300, st="open"):
    return {"id": i, "contract_id": cid, "buy_price": price, "epoch_open": eo,
            "duration_s": du, "status": st}


def c(cid, price=10.0, pt=NOW - 10):
    return {"contract_id": cid, "buy_price": price, "purchase_time": pt}


def pf(*cs, **kw):
    p = {"account_ref": "acc1", "environment": "demo", "as_of": NOW - 1,
         "complete": True, "contracts": list(cs)}
    p.update(kw)
    return p


def rec(db, p, **kw):
    kw.setdefault("db_intents", [])
    return reconcile_orders(db, p, now=NOW, expected_session=EXP, **kw)


def test_empty_and_complete_is_safe():
    r = rec([], pf())
    assert r["reconciliation_consistent"] and r["safe_to_submit_new_order"]


def test_open_position_consistent_but_not_safe():
    r = rec([o(1, 111)], pf(c(111)))
    assert r["reconciliation_consistent"] and not r["safe_to_submit_new_order"]


def test_pending_expected_not_safe():
    r = rec([o(1, 111)], pf())
    assert r["pending_expected"] == [1]
    assert r["reconciliation_consistent"] and not r["safe_to_submit_new_order"]


def test_expired_missing_is_divergence():
    r = rec([o(1, 111, eo=NOW - 1000)], pf())
    assert r["open_in_db_missing_at_broker"] == [1]
    assert not r["reconciliation_consistent"]


def test_unrecorded_and_in_flight():
    r = rec([], pf(c(5, pt=NOW - 500), c(6, pt=NOW - 5)))
    assert r["unrecorded_at_broker"] == [5] and r["in_flight"] == [6]
    assert not r["reconciliation_consistent"] and not r["safe_to_submit_new_order"]


def test_closed_in_db_open_at_broker():
    r = rec([o(1, 111, st="won")], pf(c(111)))
    assert r["closed_in_db_open_at_broker"] and not r["reconciliation_consistent"]


def test_nan_db_price_is_malformed():
    for bad in (float("nan"), float("inf"), -1.0, 0, True, None, "x", []):
        r = rec([o(1, 111, price=bad)], pf(c(111)))
        assert r["malformed_db_rows"] == 1 and not r["reconciliation_consistent"], bad


def test_broker_duplicate_is_conflict_even_if_equal():
    r = rec([o(1, 111)], pf(c(111, 999.0), c(111, 1.0)))
    assert r["duplicate_broker_contracts"] == [111]
    assert not r["reconciliation_consistent"]
    r = rec([o(1, 111)], pf(c(111), c(111)))
    assert r["duplicate_broker_contracts"] == [111] and not r["reconciliation_consistent"]


def test_price_mismatch_and_missing_or_bad_broker_price_is_malformed():
    assert rec([o(1, 111)], pf(c(111, 11.0)))["price_mismatch"]
    for bad in (None, float("nan"), "abc", -3):
        r = rec([o(1, 111)], pf(c(111, bad)))
        assert r["malformed_broker_items"] == 1 and not r["reconciliation_consistent"]
    assert rec([o(1, 111)], pf(c(111, "10.00")))["reconciliation_consistent"]


def test_decimal_cents_no_float_noise():
    assert not rec([o(1, 111, price=0.1 + 0.2)], pf(c(111, "0.30")))["price_mismatch"]


def test_future_epoch_open_malformed():
    r = rec([o(1, 111, eo=NOW + 10_000)], pf(c(111)))
    assert r["malformed_db_rows"] == 1 and not r["reconciliation_consistent"]


def test_bad_duration_malformed():
    for du in (0, -5, 10**9, 3.5, True, None):
        assert rec([o(1, 111, du=du)], pf(c(111)))["malformed_db_rows"] == 1


def test_status_list_does_not_raise():
    r = rec([o(1, 111, st=[])], pf())
    assert r["unknown_status_rows"] == [1] and not r["reconciliation_consistent"]
    r = rec([o(1, 111, st={})], pf())
    assert not r["reconciliation_consistent"]


def test_duplicate_db_rows_and_ids():
    r = rec([o(1, 111), o(2, 111)], pf(c(111)))
    assert r["duplicate_contract_rows"] and not r["reconciliation_consistent"]
    r = rec([o(1, 111), o(1, 222)], pf())
    assert r["malformed_db_rows"] == 1


def test_open_without_contract_id():
    r = rec([o(1, None)], pf())
    assert r["open_without_contract_id"] == [1] and not r["reconciliation_consistent"]


def test_error_row_without_contract_ok_but_bad_cid_malformed():
    assert rec([o(1, None, st="error")], pf())["reconciliation_consistent"]
    for bad in (0, -1, 1.5, True, "abc", ""):
        assert rec([o(1, bad)], pf())["malformed_db_rows"] == 1


def test_session_binding():
    assert "session_mismatch" in rec([], pf(account_ref="other"))["input_errors"]
    assert "session_mismatch" in rec([], pf(environment="real"))["input_errors"]
    r = reconcile_orders([], pf(), now=NOW, db_intents=[],
                         expected_session={"account_ref": "acc1", "environment": "real"})
    assert "bad_expected_session" in r["input_errors"] and not r["safe_to_submit_new_order"]


def test_incomplete_or_stale_portfolio_empty_list_proves_nothing():
    assert not rec([], pf(complete=False))["safe_to_submit_new_order"]
    assert not rec([], pf(complete="yes"))["safe_to_submit_new_order"]
    assert not rec([], pf(as_of=NOW - 3600))["safe_to_submit_new_order"]
    assert not rec([], pf(as_of=None))["safe_to_submit_new_order"]
    assert not rec([], pf(as_of=NOW + 5000))["safe_to_submit_new_order"]


def test_garbage_inputs_fail_closed_never_raise():
    for db, p in ((None, pf()), ([], None), ([], {}), ("abc", pf()),
                  ([1, 2], pf()), ([], pf(contracts=None)), ([], pf(contracts="x"))):
        r = rec(db, p)
        assert not r["safe_to_submit_new_order"] and not r["reconciliation_consistent"]
    r = reconcile_orders([], pf(), now="x", expected_session=EXP, db_intents=[])
    assert not r["safe_to_submit_new_order"]
    r = rec([], pf(), grace_s=-1)
    assert not r["safe_to_submit_new_order"]


def test_malformed_broker_item_blocks():
    r = rec([], pf("junk", {"contract_id": 0}))
    assert r["malformed_broker_items"] == 2 and not r["safe_to_submit_new_order"]


def test_read_orders_select_only():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY, decision_id INT, contract_id INT,"
                 " buy_price REAL, epoch_open INT, duration_s INT, status TEXT)")
    conn.execute("INSERT INTO orders VALUES (1,1,111,10.0,?,300,'open')", (NOW - 10,))
    conn.commit()
    n = conn.total_changes
    rows = read_orders(conn)
    assert rows[0]["contract_id"] == 111 and conn.total_changes == n
    assert rec(rows, pf(c(111)))["reconciliation_consistent"]


def test_error_row_garbage_fields_fail_closed():
    r = rec([{"id": 1, "status": "error", "contract_id": None, "buy_price": "garbage",
              "epoch_open": None, "duration_s": -1}], pf())
    assert r["malformed_db_rows"] == 1
    assert not r["reconciliation_consistent"] and not r["safe_to_submit_new_order"]
    r = rec([o(1, None, st="error", price=float("nan"))], pf())
    assert r["malformed_db_rows"] == 1
    r = rec([o(1, None, du=-1)], pf())
    assert r["malformed_db_rows"] == 1 and not r["open_without_contract_id"]
