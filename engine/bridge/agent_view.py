"""Pure versioned nine-agent view, PREPARATORY NOT WIRED.

Separate from telemetry v4: cannot be passed into its legacy snapshot or queue.
Closed reason codes render short decision summaries, never raw prompts/reasoning.
Caller supplies observed monotonic times. No collection, network or UI execution.
"""
from __future__ import annotations
import json
import math
from dataclasses import dataclass, field
from types import MappingProxyType

VERSION = 'agent_view_v1'
STALE_AFTER_S = 30.0
MAX_BYTES = 4096
AGENT_IDS = ('favor','contra','analyst_technical','analyst_volatility','analyst_news','entry_timer','timemachine','analyst_context_score','synthesis')
DISPLAY_NAMES = MappingProxyType(dict(zip(AGENT_IDS,('Hikari','Yami','Kairo','Raiden','Fumi','Tokei','Azathoth','Atlas','Fogueira'))))
AGENT_STATUS = frozenset(('observing','analyzing','voted','unavailable','stale'))
REASON_CODE_MAP = MappingProxyType({
    'unknown':'sem atualização disponível',
    'analyzing':'análise em andamento',
    'observing':'observando dados',
    'approve':'voto favorável à entrada',
    'reject':'voto contrário à entrada',
    'abstain':'sem evidência para votar',
    'model_unavailable':'modelo indisponível',
    'invalid_response':'resposta inválida da IA',
    'external_not_applicable':'não aplicável ao ativo',
})

class AgentViewError(ValueError):
    pass

def _number(value,lo=0,hi=1e12):
    try:return type(value) in (int,float) and math.isfinite(value) and lo<=value<=hi
    except OverflowError:return False

def _entry_ok(entry):
    if type(entry) is not dict or set(entry)!={'id','status','vote','confidence','age','reason_code'}:return False
    if type(entry['id']) is not str or entry['id'] not in AGENT_IDS:return False
    if type(entry['status']) is not str or entry['status'] not in AGENT_STATUS:return False
    code=entry['reason_code']
    if type(code) is not str or code not in REASON_CODE_MAP:return False
    vote,confidence,age=entry['vote'],entry['confidence'],entry['age']
    if vote is not None and type(vote) is not bool:return False
    if (vote is None)!=(confidence is None):return False
    if confidence is not None and not _number(confidence,0,1):return False
    if age is not None and not _number(age):return False
    status=entry['status']
    if status=='unavailable':
        return vote is None and confidence is None and age is None and code in ('unknown','model_unavailable','invalid_response')
    if age is None:return False
    if status=='stale':return age>STALE_AFTER_S and code=='unknown' and vote is None and confidence is None
    if age>STALE_AFTER_S:return False
    if status=='voted':
        return type(vote) is bool and code==('approve' if vote else 'reject')
    return vote is None and confidence is None and code in ('observing','analyzing','abstain','external_not_applicable')

def validate_agent_view(view):
    """Return fixed error code, never data, coerce nothing."""
    if type(view) is not dict or set(view)!={'v','agents'}:return 'invalid_envelope'
    if type(view['v']) is not str or view['v']!=VERSION:return 'invalid_version'
    if type(view['agents']) is not list or len(view['agents'])!=9:return 'invalid_agents'
    seen=set()
    for entry in view['agents']:
        if not _entry_ok(entry):return 'invalid_agent'
        if entry['id'] in seen:return 'duplicate_agent'
        seen.add(entry['id'])
    if seen!=set(AGENT_IDS):return 'invalid_ids'
    try:
        if len(json.dumps(view,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode())>MAX_BYTES:return 'oversize'
    except Exception:return 'invalid_json'
    return None

def build_agent_view(agent_votes,*,now_mono):
    """Explicit acquired records, no raw rationale or permissive conversions.

    Missing ID is absent; present record must contain exact observed fields.
    Stale records lose vote/confidence instead of looking current. Unknown ID or
    malformed original value rejects the whole view, before serialization.
    """
    if type(agent_votes) is not dict or not _number(now_mono):raise AgentViewError('invalid_input')
    if any(type(k) is not str or k not in AGENT_IDS for k in agent_votes):raise AgentViewError('invalid_ids')
    out=[]
    for name in AGENT_IDS:
        if name not in agent_votes:
            out.append(dict(id=name,status='unavailable',vote=None,confidence=None,age=None,reason_code='unknown'))
            continue
        data=agent_votes[name]
        if type(data) is not dict or set(data)!={'status','vote','confidence','observed_mono','reason_code'}:
            raise AgentViewError('invalid_record')
        timestamp=data['observed_mono']
        if not _number(timestamp) or timestamp>now_mono:raise AgentViewError('invalid_clock')
        age=now_mono-timestamp
        original=dict(id=name,status=data['status'],vote=data['vote'],confidence=data['confidence'],age=0.,reason_code=data['reason_code'])
        # Validate original types/semantics before stale hides a bad value.
        if not _entry_ok(original) or original['status'] in ('stale','unavailable'):
            raise AgentViewError('invalid_record')
        if age>STALE_AFTER_S:
            original.update(status='stale',vote=None,confidence=None,age=age,reason_code='unknown')
        else:original['age']=age
        out.append(original)
    view={'v':VERSION,'agents':out}
    if validate_agent_view(view) is not None:raise AgentViewError('invalid_view')
    return view

@dataclass(frozen=True)
class AgentViewFacts:
    agent_votes: dict = field(default_factory=dict)

def build_agent_view_from_facts(facts,now_mono):
    if type(facts) is not AgentViewFacts:raise AgentViewError('invalid_facts')
    return build_agent_view(facts.agent_votes,now_mono=now_mono)
