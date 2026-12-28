#!/usr/bin/env python3
"""
Offline acceptance harness for session pin + strict risk restart.
Serves Runbook Aceite 2. ASCII only. No network.
"""

import sys
import os
import tempfile
import shutil

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from engine.application.forex_dedicated_demo_session import (
    DedicatedDemoPin,
    validate_dedicated_demo_session,
)
from engine.risk.forex_strict_database import (
    provision_demo_risk_database,
    open_demo_risk_database,
)

PAIRS = {
    p: "dot-" + "a" * 32 + ":forex:" + p
    for p in ("frxEURUSD", "frxGBPUSD", "frxUSDJPY")
}

DEMO_LOGINID = os.environ.get("ODT_ACEITE_DEMO_LOGINID", "DOTFAKE01")

VALID_PAYLOAD = {
    "loginid": DEMO_LOGINID,
    "is_virtual": 1,
    "currency": "USD",
    "environment": "demo",
    "broker": "deriv",
}

PIN = DedicatedDemoPin(expected_loginid=DEMO_LOGINID, expected_currency="USD")

def check(name, fn):
    try:
        result = fn()
        if result is True:
            return True, ""
        else:
            return False, "expected True got " + repr(result)
    except Exception as e:
        return False, type(e).__name__ + ": " + str(e)

def main():
    results = []

    def c1():
        res = validate_dedicated_demo_session(VALID_PAYLOAD, pin=PIN)
        return res.allowed is True
    ok, reason = check("pin_accepts_exact_vrtc", c1)
    results.append(("pin_accepts_exact_vrtc", ok, reason))

    def c2():
        payload = dict(VALID_PAYLOAD)
        payload["loginid"] = "CR0000000"
        res = validate_dedicated_demo_session(payload, pin=PIN)
        return res.allowed is False
    ok, reason = check("pin_refuses_real_loginid", c2)
    results.append(("pin_refuses_real_loginid", ok, reason))

    def c3():
        payload = dict(VALID_PAYLOAD)
        payload["loginid"] = "VRTC0000000"
        res = validate_dedicated_demo_session(payload, pin=PIN)
        return res.allowed is False
    ok, reason = check("pin_refuses_wrong_vrtc", c3)
    results.append(("pin_refuses_wrong_vrtc", ok, reason))

    def c4():
        payload = dict(VALID_PAYLOAD)
        payload["note"] = "x"
        res = validate_dedicated_demo_session(payload, pin=PIN)
        return res.allowed is False
    ok, reason = check("pin_refuses_extra_field", c4)
    results.append(("pin_refuses_extra_field", ok, reason))

    def c5():
        payload = dict(VALID_PAYLOAD)
        payload["token"] = "x"
        res = validate_dedicated_demo_session(payload, pin=PIN)
        return res.allowed is False
    ok, reason = check("pin_refuses_secret_like_field", c5)
    results.append(("pin_refuses_secret_like_field", ok, reason))

    def c6():
        payload = dict(VALID_PAYLOAD)
        payload["is_virtual"] = True
        res = validate_dedicated_demo_session(payload, pin=PIN)
        return res.allowed is False
    ok, reason = check("pin_refuses_bool_is_virtual", c6)
    results.append(("pin_refuses_bool_is_virtual", ok, reason))

    tmpdir = None
    try:
        tmpdir = tempfile.mkdtemp(prefix="aceite2_")
        db_path = os.path.join(tmpdir, "risk.db")
        now_ms_prov = 86400000 + 1000
        receipt = provision_demo_risk_database(path=db_path, pair_scopes=PAIRS, now_ms=now_ms_prov)
        now_ms_open = 86400000 + 5000
        conn = open_demo_risk_database(path=db_path, receipt=receipt, pair_scopes=PAIRS, now_ms=now_ms_open)
        conn.close()
        ok = True
        reason = ""
    except Exception as e:
        ok = False
        reason = type(e).__name__ + ": " + str(e)
    finally:
        if tmpdir and os.path.exists(tmpdir):
            shutil.rmtree(tmpdir, ignore_errors=True)
    results.append(("strict_restart_ok", ok, reason))

    def c8():
        tmpdir = tempfile.mkdtemp(prefix="aceite2_missing_")
        try:
            db_path = os.path.join(tmpdir, "nonexistent.db")
            now_ms_prov = 86400000 + 1000
            receipt = provision_demo_risk_database(path=db_path, pair_scopes=PAIRS, now_ms=now_ms_prov)
            os.remove(db_path)
            now_ms_open = 86400000 + 5000
            conn = open_demo_risk_database(path=db_path, receipt=receipt, pair_scopes=PAIRS, now_ms=now_ms_open)
            conn.close()
            return False
        except ValueError:
            return True
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
    ok, reason = check("strict_restart_refuses_missing", c8)
    results.append(("strict_restart_refuses_missing", ok, reason))

    tmpdir = None
    try:
        tmpdir = tempfile.mkdtemp(prefix="aceite2_rewind_")
        db_path = os.path.join(tmpdir, "risk.db")
        now_ms_prov = 86400000 + 1000
        receipt = provision_demo_risk_database(path=db_path, pair_scopes=PAIRS, now_ms=now_ms_prov)
        now_ms_open = 86400000 + 500
        conn = open_demo_risk_database(path=db_path, receipt=receipt, pair_scopes=PAIRS, now_ms=now_ms_open)
        conn.close()
        ok = False
        reason = "expected ValueError, got success"
    except ValueError:
        ok = True
        reason = ""
    except Exception as e:
        ok = False
        reason = type(e).__name__ + ": " + str(e)
    finally:
        if tmpdir and os.path.exists(tmpdir):
            shutil.rmtree(tmpdir, ignore_errors=True)
    results.append(("strict_restart_refuses_clock_rewind", ok, reason))

    pass_count = 0
    fail_count = 0
    for name, ok, reason in results:
        if ok:
            print(name + " PASS")
            pass_count += 1
        else:
            print(name + " FAIL: " + reason)
            fail_count += 1
    print("RESULT: " + str(pass_count) + " PASS, " + str(fail_count) + " FAIL")
    return 0 if fail_count == 0 else 1

if __name__ == "__main__":
    sys.exit(main())
