"""Pure baseline planners for forex shadow mode. No I/O, DB, scheduler, transport, or entry policy."""
from decimal import Decimal
import hashlib, re

# issue 8: sombra alinhada ao universo do motor (25 pares forex reais).
from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112 as _UNI
VALID_PAIRS = (('frxEURUSD', 'frxGBPUSD', 'frxUSDJPY')
               + tuple(sorted(_UNI - {'frxEURUSD', 'frxGBPUSD', 'frxUSDJPY'})))
SCOPE_DURATION = 900
DEFAULT_SEED = 19
STAKE = Decimal('1')
MAX_EPOCH = 2**53 - SCOPE_DURATION
MAX_SEED = 2**32 - 1
SIGNAL_ID_RE = re.compile(r'^[A-Za-z0-9_:.-]{1,96}$')
PROVENANCE_RE = re.compile(r'^.{1,128}$')

def _v_signal(s):
    if type(s) is not str or not SIGNAL_ID_RE.fullmatch(s): raise ValueError('signal_id must be 1-96 alnum _:.-')
def _v_pair(s):
    if type(s) is not str or s not in VALID_PAIRS: raise ValueError(f'invalid pair: {s}')
def _v_epoch(v):
    if type(v) is not int or v <= 0 or v > MAX_EPOCH: raise ValueError('entry_epoch must be positive int')
def _v_seed(v):
    if type(v) is not int or v < 0 or v > MAX_SEED: raise ValueError('seed must be int 0..2**32-1')
def _v_dec(d, n):
    if not isinstance(d, Decimal) or not d.is_finite() or d <= 0: raise ValueError(f'{n} must be finite positive Decimal')
def _v_prov(v, n):
    if type(v) is not str or not v or not PROVENANCE_RE.fullmatch(v): raise ValueError(f'{n} provenance must be nonempty string <=128')

def _bit(data): return int.from_bytes(hashlib.sha256(data).digest()[:1], 'big') & 1
def _det_call(sid, sym, ep, sd): return _bit(f'{sid}|{sym}|{ep}|{sd}'.encode()) == 1

def _plan(sid, sym, ep, sd, kind):
    ex = ep + SCOPE_DURATION
    side = 'CALL' if kind == 'always_call' else ('CALL' if _det_call(sid, sym, ep, sd) else 'PUT')
    return dict(signal_id=sid, symbol=sym, entry_epoch=ep, expiry_epoch=ex, seed=sd, side=side, kind=kind,
                stage='planned', hypothetical=True, execution_allowed=False, profit=None, result=None, payout=None,
                currency='USD', stake='1', duration_s=900, environment='demo')

def plan_baselines(signal_id: str, symbol: str, entry_epoch: int, seed: int = DEFAULT_SEED) -> tuple[dict, dict]:
    _v_signal(signal_id); _v_pair(symbol); _v_epoch(entry_epoch); _v_seed(seed)
    return (_plan(signal_id, symbol, entry_epoch, seed, 'always_call'),
            _plan(signal_id, symbol, entry_epoch, seed, 'seeded_coin'))

def _v_prices(prices, plan):
    if prices is None: raise ValueError('prices required')
    for k in ('symbol','entry_epoch','expiry_epoch','entry_price','exit_price','provenance'):
        if k not in prices: raise ValueError(f'prices missing {k}')
    if prices['symbol'] != plan['symbol']: raise ValueError('prices symbol mismatch')
    if prices['entry_epoch'] != plan['entry_epoch']: raise ValueError('prices entry_epoch mismatch')
    if prices['expiry_epoch'] != plan['expiry_epoch']: raise ValueError('prices expiry_epoch mismatch')
    _v_prov(prices['provenance'], 'prices')
    _v_dec(prices['entry_price'], 'entry_price'); _v_dec(prices['exit_price'], 'exit_price')
    return prices['entry_price'], prices['exit_price'], prices['provenance']

def _v_payouts(payouts, plan):
    if payouts is None: raise KeyError('payouts missing')
    for k in ('symbol','entry_epoch','expiry_epoch','provenance'):
        if k not in payouts: raise KeyError(f'payouts missing {k}')
    if payouts['symbol'] != plan['symbol']: raise ValueError('payouts symbol mismatch')
    if payouts['entry_epoch'] != plan['entry_epoch']: raise ValueError('payouts entry_epoch mismatch')
    if payouts['expiry_epoch'] != plan['expiry_epoch']: raise ValueError('payouts expiry_epoch mismatch')
    _v_prov(payouts['provenance'], 'payouts')
    return payouts['provenance']

def _v_payout(payouts, side):
    if side not in payouts: raise KeyError(f'payout_{side}_missing')
    v = payouts[side]
    if not isinstance(v, Decimal) or not v.is_finite() or v < STAKE: raise ValueError(f'payout {side} must be finite Decimal >= {STAKE}')
    return v

def _settled(pl, ep, xp, pt, res, reason, prof, price_ref, payout_ref):
    d = dict(pl)
    d.update(stage='settled', result=res, reason=reason,
             profit=str(prof) if prof is not None else None,
             payout_total=str(pt) if pt is not None else None,
             entry_price=str(ep) if ep is not None else None,
             exit_price=str(xp) if xp is not None else None,
             price_ref=price_ref, payout_ref=payout_ref)
    return d

def settle_baselines(plans: tuple[dict, dict], *, prices: dict | None, payouts: dict | None) -> tuple[dict, dict]:
    if not isinstance(plans, tuple) or len(plans) != 2: raise ValueError('plans must be tuple of 2')
    p1, p2 = plans
    if p1['signal_id'] != p2['signal_id'] or p1['symbol'] != p2['symbol'] or p1['entry_epoch'] != p2['entry_epoch']: raise ValueError('plans mismatch')
    if plans != plan_baselines(p1['signal_id'], p1['symbol'], p1['entry_epoch'], p1['seed']): raise ValueError('plans forged')
    if prices is None:
        return tuple(_settled(p, None, None, None, 'unavailable', 'prices_unavailable', None, None, None) for p in plans)
    try: ep, xp, price_ref = _v_prices(prices, p1)
    except ValueError as e:
        if 'missing' in str(e): return tuple(_settled(p, None, None, None, 'unavailable', 'prices_unavailable', None, None, None) for p in plans)
        raise
    try: payout_ref = _v_payouts(payouts, p1)
    except (KeyError, ValueError) as e:
        if isinstance(e, KeyError) and 'missing' in str(e):
            return tuple(_settled(p, ep, xp, None, 'unavailable', 'payout_evidence_missing', None, price_ref, None) for p in plans)
        raise
    out = []
    for pl in (p1, p2):
        side = pl['side']
        try: pt = _v_payout(payouts, side)
        except KeyError: out.append(_settled(pl, ep, xp, None, 'unavailable', f'payout_{side}_missing', None, price_ref, payout_ref)); continue
        except ValueError: raise
        if xp > ep: res = 'win' if side == 'CALL' else 'loss'
        elif xp < ep: res = 'win' if side == 'PUT' else 'loss'
        else: res = 'unavailable'
        if res == 'unavailable': reason, prof = 'tie_policy_unverified', None
        elif res == 'win': reason, prof = None, pt - STAKE
        else: reason, prof = None, -STAKE
        out.append(_settled(pl, ep, xp, pt, res, reason, prof, price_ref, payout_ref))
    return (out[0], out[1])
