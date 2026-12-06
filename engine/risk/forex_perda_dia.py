import math
import sys
from datetime import datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo


def inicio_dia_brt_s(now_s):
    if type(now_s) not in (int, float) or not math.isfinite(now_s):
        raise ValueError("invalid_now_s")
    tz = ZoneInfo("America/Sao_Paulo")
    dt = datetime.fromtimestamp(now_s, tz)
    meia = dt.replace(hour=0, minute=0, second=0, microsecond=0)
    return int(meia.timestamp())


def net_dia_conta(conn, ref, inicio_s):
    rows = conn.execute(
        "SELECT settle_profit FROM order_intents WHERE (scope=? OR scope LIKE ?) AND state='settled' AND settle_epoch >= ?",
        (ref, ref + ":%", inicio_s),
    ).fetchall()
    total = Decimal(0)
    for (valor,) in rows:
        if valor is None:
            raise ValueError("invalid_settle_profit")
        try:
            parte = Decimal(str(valor))
        except (InvalidOperation, ValueError, TypeError):
            raise ValueError("invalid_settle_profit") from None
        if not parte.is_finite():
            raise ValueError("invalid_settle_profit")
        total += parte
    return total


def ref_da_conta(pair_scopes):
    refs = {scope.split(":")[0] for scope in pair_scopes.values()}
    if len(refs) != 1:
        print(f"forex_perda_dia: invalid_pair_scopes_ref (refs distintos: {len(refs)})", file=sys.stderr)
        raise ValueError("invalid_pair_scopes_ref")
    return next(iter(refs))
