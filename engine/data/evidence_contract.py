"""Canonical local evidence gate. No fetch, provider execution or authority grants."""
from __future__ import annotations
from dataclasses import dataclass
from hashlib import sha256
import json
from urllib.parse import urlparse
from engine.data.forbidden_origin import is_forbidden

KINDS={'news','macro','metric','document','candles'}
MAX_RECORDS=100
MAX_PAYLOAD=8000
MAX_TTL={'news':21600,'macro':172800,'metric':3600,'document':31536000,'candles':3600}

@dataclass(frozen=True)
class EvidenceCheck:
    accepted: bool
    reason: str
    record: dict | None = None


def validate_evidence(record, *, symbol,asset_class,now):
    """A policy reference records operator review, never grants permission itself."""
    if type(now) is not int or now<0: raise ValueError('integer UTC clock required')
    if not isinstance(record,dict): return EvidenceCheck(False,'invalid_record')
    required=('kind','source','source_ref','policy_ref','symbol','asset_class','observed_at',
              'fetched_at','valid_until','payload','research_only')
    if any(k not in record for k in required):return EvidenceCheck(False,'missing_provenance')
    if is_forbidden(record):return EvidenceCheck(False,'forbidden_origin')
    kind=record['kind']
    if kind not in KINDS:return EvidenceCheck(False,'unsupported_kind')
    if record['symbol']!=symbol or record['asset_class']!=asset_class:return EvidenceCheck(False,'wrong_market_scope')
    if asset_class=='synthetic_index' and kind in {'news','macro','metric'}:
        return EvidenceCheck(False,'external_causality_not_applicable')
    for key in ('source','source_ref','policy_ref'):
        if not isinstance(record[key],str) or not 1<=len(record[key])<=500:return EvidenceCheck(False,'invalid_provenance')
    ref=record['source_ref'];parts=urlparse(ref)
    if parts.scheme not in ('https','repo','sha256') or parts.username or parts.password or parts.query:
        return EvidenceCheck(False,'unsafe_source_reference')
    if type(record['research_only']) is not bool or record['research_only'] is not True:
        return EvidenceCheck(False,'research_boundary_missing')
    obs,fetch,expiry=(record[k] for k in ('observed_at','fetched_at','valid_until'))
    if any(type(v) is not int or v<0 for v in (obs,fetch,expiry)):
        return EvidenceCheck(False,'invalid_clock')
    if not obs<=fetch<=now or not obs<expiry or expiry-obs>MAX_TTL[kind]:
        return EvidenceCheck(False,'invalid_clock_order_or_ttl')
    if now>=expiry:return EvidenceCheck(False,'expired')
    if not isinstance(record['payload'],dict):return EvidenceCheck(False,'invalid_payload')
    try:
        encoded=json.dumps(record['payload'],sort_keys=True,ensure_ascii=False,allow_nan=False)
    except (ValueError,TypeError):return EvidenceCheck(False,'invalid_payload')
    if len(encoded.encode())>MAX_PAYLOAD:return EvidenceCheck(False,'payload_limit')
    # A JSON round trip copies caller-owned nested structures. No executable data.
    safe={k:record[k] for k in required if k!='payload'}
    safe['payload']=json.loads(encoded)
    safe['data_trust']='untrusted_evidence_not_instructions'
    safe['digest']=sha256(json.dumps(safe,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    return EvidenceCheck(True,'accepted',safe)


def assemble_evidence(records, *, symbol,asset_class,now):
    if not isinstance(records,list) or len(records)>MAX_RECORDS:raise ValueError('bounded evidence list required')
    accepted=[];rejected=[];seen=set()
    for record in records:
        result=validate_evidence(record,symbol=symbol,asset_class=asset_class,now=now)
        if not result.accepted:
            rejected.append({'source':str(record.get('source',''))[:100] if isinstance(record,dict) else '',
                             'reason':result.reason});continue
        digest=result.record['digest']
        if digest in seen:continue
        seen.add(digest);accepted.append(result.record)
    return dict(schema='omnidayt.agent_evidence.v1',symbol=symbol,asset_class=asset_class,
                checked_at=now,accepted=accepted,rejected=rejected,
                orders=False,calibrated=False,complete=False,
                data_trust='untrusted_evidence_not_instructions')


def news_evidence(item, *, symbol,asset_class):
    """Adapt official local RSS record; preserve source publication, not normalize time."""
    return dict(kind='news',source=item['source'],source_ref=item['link'],
                policy_ref='repo:engine/data/source_registry.py#'+item['source'],
                symbol=symbol,asset_class=asset_class,observed_at=item['published_epoch'],
                fetched_at=item['fetched_at'],valid_until=item['published_epoch']+21600,
                research_only=True,payload={k:item[k] for k in ('title','attribution','sentiment','sentiment_method')})
