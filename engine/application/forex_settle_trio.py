"""Canonical settlement evidence shared by recovery paths."""
import hashlib
from decimal import Decimal, InvalidOperation


def derive_settle_trio(*, intent_key, contract_id, status, is_sold, profit,
                       sell_time=None, date_expiry=None, read_at_ms=None):
    if is_sold is not True or status not in ('won', 'lost', 'sold'):
        return None
    try:
        value = Decimal(str(profit))
        if not value.is_finite():
            return None
        canonical = format(value.normalize(), 'f')
    except (InvalidOperation, ValueError, TypeError):
        return None
    settled_status = status
    if status == 'sold':
        settled_status = 'won' if value > 0 else 'lost' if value < 0 else 'tie'
    for candidate, origin in ((sell_time, 'sell_time'), (date_expiry, 'date_expiry')):
        if candidate is None:
            continue
        if type(candidate) is not int or not 1 <= candidate <= 10**11:
            return None
        if 1 <= candidate <= 10**11:
            return {'profit': canonical, 'status': settled_status, 'epoch': candidate, 'origin': origin}
    if read_at_ms is not None:
        if type(read_at_ms) is not int:
            return None
        epoch = read_at_ms // 1000
        if not 1 <= epoch <= 10**11:
            return None
        return {'profit': canonical, 'status': settled_status, 'epoch': epoch, 'origin': 'read_at'}
    return None


def settle_digest(source, *, intent_key, contract_id, status, profit, epoch, origin):
    if source not in ('rearm', 'heal'):
        raise ValueError('invalid_settlement_source')
    material = f'{source}:{origin}|{intent_key}|{contract_id}|{status}|{profit}|{epoch}'
    return hashlib.sha256(material.encode()).hexdigest()
