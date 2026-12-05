"""Inert first bridge cut: exact persisted decision -> read-only quote only.

No executor/intent/buy, no authority or source-freshness claim. The caller supplies
an isolated already-open database and a verified read-only quote port. Default
OFF does not inspect either. ON remains preparatory, never purchase eligibility.
"""
from decimal import Decimal
import hashlib
import json
from engine.data.deriv_demo_readonly import DemoReadOnlySession


class QuotePreparationError(RuntimeError):
    pass


def _valid_stake(stake_usd):
    if type(stake_usd) is not Decimal or not stake_usd.is_finite() or stake_usd<=0:
        raise QuotePreparationError('invalid_stake')


def _decision(conn, decision_id, extra_symbols=None, forex_symbols=None, stake_usd=Decimal("1")):
    _valid_stake(stake_usd)
    if type(decision_id) is not int or decision_id<=0:
        raise QuotePreparationError('exact_decision_id_required')
    # Opt-in Driver v15 (sintetico 24/7): extra_symbols ADITIVO e disjunto do
    # namespace frx; default None mantem os 3 pares forex exatos.
    if not (extra_symbols is None or (type(extra_symbols) is frozenset
            and all(type(s) is str and not s.startswith('frx')
                    for s in extra_symbols))):
        raise QuotePreparationError('invalid_extra_symbols')
    # v22x37b (decisão registrada): forex_symbols ADITIVO sobre o
    # namespace frx (universo de 25 negociado na DEMO); default None =
    # 3 majors exatos (contrato legado intacto).
    if not (forex_symbols is None or (type(forex_symbols) is frozenset
            and all(type(s) is str and s.startswith('frx')
                    for s in forex_symbols))):
        raise QuotePreparationError('invalid_forex_symbols')
    valid_symbols = {'frxEURUSD','frxGBPUSD','frxUSDJPY'} | (
        extra_symbols if type(extra_symbols) is frozenset else frozenset()) | (
        forex_symbols if type(forex_symbols) is frozenset else frozenset())
    rows=conn.execute('''SELECT d.id,d.signal_id,s.symbol,s.epoch,d.direction,d.payout,
        d.duration_s,d.approved,d.stake FROM decisions d JOIN signals s ON s.id=d.signal_id
        WHERE d.id=?''',(decision_id,)).fetchall()
    if len(rows)!=1:
        raise QuotePreparationError('persisted_decision_missing')
    row=tuple(rows[0])
    if (row[2] not in valid_symbols or type(row[3]) is not int
            or row[3]<=0 or row[4] not in {'CALL','PUT'} or row[6]!=900 or row[7]!=1
            or Decimal(str(row[8]))!=stake_usd):
        raise QuotePreparationError('persisted_decision_not_demo_quote_scope')
    payout=Decimal(str(row[5]))
    if not payout.is_finite() or payout<=0:
        raise QuotePreparationError('persisted_payout_invalid')
    return row


async def prepare_decision_quote(*, enabled=False, conn=None, decision_id=None, quote_port=None, stake_usd=Decimal("1")):
    _valid_stake(stake_usd)
    if type(enabled) is not bool:
        raise QuotePreparationError('strict_boolean_required')
    base=dict(execution_allowed=False,purchase_allowed=False,orders_sent=0,environment='demo')
    if not enabled:
        return dict(base,status='disabled')
    if type(quote_port) is not DemoReadOnlySession:
        raise QuotePreparationError('verified_readonly_port_required')
    before=_decision(conn,decision_id,stake_usd=stake_usd)
    quote=await quote_port.proposal(symbol=before[2],direction=before[4])
    if _decision(conn,decision_id,stake_usd=stake_usd)!=before:
        raise QuotePreparationError('decision_changed_during_quote')
    if (quote.get('can_buy') is not False or quote.get('environment')!='demo'
            or quote.get('symbol')!=before[2] or quote.get('direction')!=before[4]
            or quote.get('duration_s')!=900 or Decimal(str(quote.get('ask_price')))!=stake_usd):
        raise QuotePreparationError('quote_scope_mismatch')
    digest=hashlib.sha256(json.dumps(before,allow_nan=False,separators=(',',':')).encode()).hexdigest()
    return dict(base,status='quote_only_prepared',decision_id=before[0],signal_id=before[1],
        decision_digest=digest,symbol=before[2],direction=before[4],duration_s=900,stake=str(stake_usd),
        quote=quote,needs_execution_bridge=True,needs_source_and_risk_revalidation=True)
