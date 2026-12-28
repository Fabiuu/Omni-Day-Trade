#!/usr/bin/env python3
"""
Offline acceptance harness for DEMO buy flag (Runbook Aceite 3).
Tests flag logic only, no purchase logic, no network, no temp files.
"""

import sys
import os

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from engine.application.forex_demo_buy_flag import DemoBuyFlag
from engine.application.forex_dedicated_demo_session import DedicatedDemoPin


def main() -> int:
    pass_count = 0
    fail_count = 0

    # Valid payload for reuse
    demo_loginid = os.environ.get('ODT_ACEITE_DEMO_LOGINID', 'DOTFAKE01')
    valid_payload = {
        'loginid': demo_loginid,
        'is_virtual': 1,
        'currency': 'USD',
        'environment': 'demo',
        'broker': 'deriv'
    }

    pin = DedicatedDemoPin(expected_loginid=demo_loginid, expected_currency='USD')

    # Check 1: flag_off_denies
    try:
        flag = DemoBuyFlag()
        if flag.enabled is not False:
            print("flag_off_denies FAIL: enabled should be False initially")
            fail_count += 1
        else:
            decision = flag.evaluate(session_payload=valid_payload)
            if decision.allowed is not False:
                print("flag_off_denies FAIL: allowed should be False when flag disabled")
                fail_count += 1
            elif 'buy_flag_disabled' not in decision.reasons:
                print("flag_off_denies FAIL: 'buy_flag_disabled' not in reasons")
                fail_count += 1
            else:
                print("flag_off_denies PASS")
                pass_count += 1
    except Exception as e:
        print(f"flag_off_denies FAIL: {type(e).__name__}")
        fail_count += 1

    # Check 2: flag_enable_refuses_bad_pin_type
    try:
        flag = DemoBuyFlag()
        flag.enable(pin=object(), session_payload=valid_payload)
        print("flag_enable_refuses_bad_pin_type FAIL: TypeError not raised")
        fail_count += 1
    except TypeError:
        print("flag_enable_refuses_bad_pin_type PASS")
        pass_count += 1
    except Exception as e:
        print(f"flag_enable_refuses_bad_pin_type FAIL: {type(e).__name__}")
        fail_count += 1

    # Check 3: flag_enable_refuses_real
    try:
        flag = DemoBuyFlag()
        real_payload = valid_payload.copy()
        real_payload['loginid'] = 'CR0000000'
        flag.enable(pin=pin, session_payload=real_payload)
        print("flag_enable_refuses_real FAIL: ValueError not raised")
        fail_count += 1
    except ValueError:
        print("flag_enable_refuses_real PASS")
        pass_count += 1
    except Exception as e:
        print(f"flag_enable_refuses_real FAIL: {type(e).__name__}")
        fail_count += 1

    # Check 4: flag_enable_ok
    try:
        flag = DemoBuyFlag()
        flag.enable(pin=pin, session_payload=valid_payload)
        if flag.enabled is not True:
            print("flag_enable_ok FAIL: enabled should be True after enable")
            fail_count += 1
        else:
            decision = flag.evaluate(session_payload=valid_payload)
            if decision.allowed is not True:
                print("flag_enable_ok FAIL: allowed should be True with valid payload")
                fail_count += 1
            else:
                print("flag_enable_ok PASS")
                pass_count += 1
    except Exception as e:
        print(f"flag_enable_ok FAIL: {type(e).__name__}")
        fail_count += 1

    # Check 5: flag_evaluate_revalidates
    try:
        flag = DemoBuyFlag()
        flag.enable(pin=pin, session_payload=valid_payload)
        tampered_payload = valid_payload.copy()
        tampered_payload['loginid'] = 'VRTC0000000'
        decision = flag.evaluate(session_payload=tampered_payload)
        if decision.allowed is not False:
            print("flag_evaluate_revalidates FAIL: allowed should be False with tampered payload")
            fail_count += 1
        else:
            print("flag_evaluate_revalidates PASS")
            pass_count += 1
    except Exception as e:
        print(f"flag_evaluate_revalidates FAIL: {type(e).__name__}")
        fail_count += 1

    # Check 6: flag_disable_clears
    try:
        flag = DemoBuyFlag()
        flag.enable(pin=pin, session_payload=valid_payload)
        flag.disable()
        if flag.enabled is not False:
            print("flag_disable_clears FAIL: enabled should be False after disable")
            fail_count += 1
        else:
            decision = flag.evaluate(session_payload=valid_payload)
            if decision.allowed is not False:
                print("flag_disable_clears FAIL: allowed should be False after disable")
                fail_count += 1
            else:
                print("flag_disable_clears PASS")
                pass_count += 1
    except Exception as e:
        print(f"flag_disable_clears FAIL: {type(e).__name__}")
        fail_count += 1

    print(f"RESULT: {pass_count} PASS, {fail_count} FAIL")
    return 0 if fail_count == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
