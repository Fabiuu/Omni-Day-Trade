"""Pure candle shadow settlement for forex. No I/O, DB, scheduler, transport, or entry policy."""
from decimal import Decimal, InvalidOperation

from engine.agents.forex_shadow_baselines import (
    plan_baselines, VALID_PAIRS, SCOPE_DURATION, DEFAULT_SEED,
    MAX_EPOCH, MAX_SEED, SIGNAL_ID_RE, STAKE,
)

MAX_CANDLES = 1024
VALID_TIE_POLICIES = ('loss', 'unavailable', 'neutral')

def V_SIGNAL(s):
    if type(s) is not str or not SIGNAL_ID_RE.fullmatch(s): raise ValueError('signal_id must be 1-96 alnum _:.-')
def V_PAIR(s):
    if type(s) is not str or s not in VALID_PAIRS: raise ValueError(f'invalid pair: {s}')
def V_EPOCH(v):
    if type(v) is not int or v <= 0 or v > MAX_EPOCH: raise ValueError('epoch must be positive int')
def V_SIDE(v):
    if v not in ('CALL', 'PUT'): raise ValueError('side must be CALL or PUT')
def V_PAYOUT(d):
    if not isinstance(d, Decimal) or not d.is_finite() or d < STAKE or d > Decimal('100'):
        raise ValueError('payout_total_config must be finite Decimal >=1 <=100')

def V_TIE_POLICY(v):
    if type(v) is not str or v not in VALID_TIE_POLICIES:
        raise ValueError('tie_policy must be "loss", "unavailable", or "neutral"')


def _validate_candles(candles, symbol, entry_epoch, expiry_epoch):
    if not isinstance(candles, list) or len(candles) > MAX_CANDLES:
        raise ValueError('candles must be list with <= 1024 items')
    selected, seen = {}, set()
    for c in candles:
        if not isinstance(c, dict): raise ValueError('candle must be dict')
        epoch = c.get('epoch')
        if type(epoch) is not int or epoch <= 0: continue
        close_epoch = epoch + 60
        if close_epoch not in (entry_epoch, expiry_epoch): continue
        if c.get('symbol') != symbol: raise ValueError('foreign symbols at boundary')
        if close_epoch in seen: raise ValueError('duplicate candle epoch')
        seen.add(close_epoch)
        close = c.get('close')
        if close is None:
            selected[close_epoch] = None
            continue
        try: close_dec = Decimal(str(close))
        except (InvalidOperation, ValueError, TypeError): raise ValueError('candle close must be valid decimal')
        if not close_dec.is_finite() or close_dec <= 0: raise ValueError('candle close must be finite positive')
        selected[close_epoch] = close_dec
    return selected

def _result(sid, sym, side, ep, ex, pt, ep_str, ex_str, res, reason, prof, tie_policy):
    return dict(schema_version=1, signal_id=sid, symbol=sym, side=side, entry_epoch=ep, expiry_epoch=ex,
        entry_price=ep_str, exit_price=ex_str, payout_total=str(pt), result=res, reason=reason,
        profit=str(prof) if prof is not None else None, hypothetical=True, execution_allowed=False,
        payout_is_live=False, payout_source='config', price_source='closed_candle_proxy',
        currency='USD', stake='1', duration_s=900, environment='demo',
        profit_is_estimate=True, tie_policy=tie_policy)

def _resolve_tie_policy(tie_policy):
    """Normalize tie_policy at public entry points. None/omitted -> 'loss'."""
    if tie_policy is None:
        return 'loss'
    return tie_policy

def settle_candle_shadow(*, signal_id: str, symbol: str, entry_epoch: int, side: str,
                        candles: list[dict], payout_total_config: Decimal | str, as_of_epoch: int,
                        tie_policy: str | None = None) -> dict:
    tie_policy = _resolve_tie_policy(tie_policy)
    V_SIGNAL(signal_id); V_PAIR(symbol); V_EPOCH(entry_epoch); V_SIDE(side)
    if type(as_of_epoch) is not int or as_of_epoch <= 0 or as_of_epoch > MAX_EPOCH: raise ValueError('as_of_epoch must be positive int')
    try: pt = Decimal(str(payout_total_config))
    except (InvalidOperation, ValueError, TypeError): raise ValueError('payout_total_config must be valid decimal string')
    V_PAYOUT(pt)
    V_TIE_POLICY(tie_policy)
    expiry = entry_epoch + SCOPE_DURATION
    if entry_epoch % 60 != 0: return _result(signal_id, symbol, side, entry_epoch, expiry, pt, None, None, 'unavailable', 'boundary_not_on_candle_close', None, tie_policy)
    if as_of_epoch < expiry: return _result(signal_id, symbol, side, entry_epoch, expiry, pt, None, None, 'pending', 'horizon_not_closed', None, tie_policy)
    selected = _validate_candles(candles, symbol, entry_epoch, expiry)
    ep = selected.get(entry_epoch)
    if ep is None: return _result(signal_id, symbol, side, entry_epoch, expiry, pt, None, None, 'unavailable', 'missing_entry_candle', None, tie_policy)
    xp = selected.get(expiry)
    if xp is None: return _result(signal_id, symbol, side, entry_epoch, expiry, pt, str(ep), None, 'unavailable', 'missing_expiry_candle', None, tie_policy)
    if xp > ep: res, reason, prof = ('win', None, pt - STAKE) if side == 'CALL' else ('loss', None, -STAKE)
    elif xp < ep: res, reason, prof = ('win', None, pt - STAKE) if side == 'PUT' else ('loss', None, -STAKE)
    else:
        if tie_policy == 'loss':
            res, reason, prof = 'loss', 'tie_loss', -STAKE
        elif tie_policy == 'unavailable':
            res, reason, prof = 'unavailable', 'tie_policy_unverified', None
        else:  # neutral
            res, reason, prof = 'neutral', 'tie_neutral', Decimal('0')
    return _result(signal_id, symbol, side, entry_epoch, expiry, pt, str(ep), str(xp), res, reason, prof, tie_policy)

def settle_candle_comparison(signal_id: str, symbol: str, entry_epoch: int, team_side: str,
                            candles: list[dict], payout_total_config: Decimal | str, as_of_epoch: int,
                            seed: int = DEFAULT_SEED, tie_policy: str | None = None) -> dict:
    tie_policy = _resolve_tie_policy(tie_policy)
    V_SIGNAL(signal_id); V_PAIR(symbol); V_EPOCH(entry_epoch); V_SIDE(team_side)
    if type(seed) is not int or seed < 0 or seed > MAX_SEED: raise ValueError('seed must be int 0..2**32-1')
    V_TIE_POLICY(tie_policy)
    plans = plan_baselines(signal_id, symbol, entry_epoch, seed=seed)
    team = dict(plans[0], side=team_side, kind='team', seed=seed)
    res = {}
    for kind, p in (('team', team), ('always_call', plans[0]), ('seeded_coin', plans[1])):
        res[kind] = settle_candle_shadow(signal_id=signal_id, symbol=symbol, entry_epoch=entry_epoch,
            side=p['side'], candles=candles, payout_total_config=payout_total_config, as_of_epoch=as_of_epoch,
            tie_policy=tie_policy)
        res[kind]['kind'] = kind
        if kind != 'team': res[kind]['seed'] = p['seed']
    return res
