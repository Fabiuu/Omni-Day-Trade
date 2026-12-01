"""Recheck existing local news evidence for NO_BUY capture, never trading grants.

Accepted means research-only evidence_contract checks passed now. This does not
prove transport authorship, account identity, operator approval or permission.
No fetch, replacement source, timestamp refresh or SourceStamp is created.
"""
from engine.data.evidence_contract import validate_evidence


def audit_news_evidence(context,*,symbol,now_ms):
    if type(now_ms) is not int or now_ms<=0:raise ValueError('positive_observed_time_required')
    base=dict(status='unavailable',reason='missing_news_evidence',research_only=True,
        source_authenticity_verified=False,execution_allowed=False,purchase_allowed=False,
        accepted=[],rejected=[])
    if type(context) is not dict:return base
    packet=context.get('forex_news_packet')
    if type(packet) is not dict:return base
    records=packet.get('agent_evidence',{}).get('accepted') if type(packet.get('agent_evidence')) is dict else None
    items=packet.get('news_items')
    if type(records) is not list or not 1<=len(records)<=5 or type(items) is not list or len(items)>5:
        return dict(base,reason='invalid_news_evidence_shape')
    expected={'federal_reserve'}|({'ecb'} if symbol=='frxEURUSD' else set())
    if symbol not in ('frxEURUSD','frxGBPUSD','frxUSDJPY'):raise ValueError('forex_pair_required')
    now=now_ms//1000;accepted=[];rejected=[];seen=set()
    for record in records:
        checked=validate_evidence(record,symbol=symbol,asset_class='forex',now=now)
        reason=checked.reason
        if checked.accepted:
            row=checked.record
            if row['kind']!='news' or row['source'] not in expected:reason='news_source_scope_mismatch'
            elif record.get('digest')!=row['digest']:reason='news_digest_mismatch'
            elif not 0<=now-row['fetched_at']<=3600:reason='news_collection_expired'
            else:
                matches=[x for x in items if type(x) is dict and (x.get('source'),x.get('link'),x.get('published_epoch'),x.get('fetched_at'))==
                    (row['source'],row['source_ref'],row['observed_at'],row['fetched_at'])]
                if len(matches)!=1:reason='news_item_binding_mismatch'
                elif any(matches[0].get(k)!=row['payload'].get(k) for k in ('title','attribution','sentiment','sentiment_method')):
                    reason='news_payload_binding_mismatch'
                elif row['digest'] not in seen:
                    seen.add(row['digest'])
                    accepted.append(dict(source=row['source'],source_ref=row['source_ref'],digest=row['digest'],
                        observed_at=row['observed_at'],fetched_at=row['fetched_at'],valid_until=row['valid_until'],
                        research_only=True))
                    continue
                else:reason='duplicate_news_evidence'
        rejected.append(dict(reason=reason))
    return dict(base,status='research_evidence_accepted' if accepted and not rejected else 'unavailable',
        reason=None if accepted and not rejected else 'news_evidence_not_eligible',accepted=accepted,rejected=rejected,
        observed_ms=now_ms,expires_not_extended=True)
