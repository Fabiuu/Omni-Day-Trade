"""Versioned panel composition, PREPARATORY NOT WIRED.

Not a relay, authenticated envelope or legacy batch. Acquisition clocks and facts
are supplied by the caller, not verified here. Agent age is a point-in-time value
at composition; a future receiver must add elapsed receive time before display.
"""
from __future__ import annotations
import json
import math
from dataclasses import dataclass,field
from engine.bridge import telemetry
from engine.bridge.agent_view import AgentViewFacts,build_agent_view_from_facts,validate_agent_view
from engine.bridge.snapshot_producer import SnapshotProducer,ObservedFacts,AsOfClocks
PANEL_VERSION='panel_snapshot_v1'
MAX_PANEL_BYTES=24576
class PanelSnapshotError(ValueError):pass

def _json_shape(value,budget,depth=0):
    """Bound original types/depth/size before converters or subvalidators."""
    if depth>10 or budget<0:raise ValueError()
    if value is None or type(value) is bool:return 5
    if type(value) is int:
        if value.bit_length()>128:raise ValueError()
        return 42
    if type(value) is float:
        if not math.isfinite(value):raise ValueError()
        return 25
    if type(value) is str:
        if len(value)>budget:raise ValueError()
        size=len(json.dumps(value,ensure_ascii=False).encode())
        if size>budget:raise ValueError()
        return size
    if type(value) in (dict,list):
        size=2
        if len(value)>1000:raise ValueError()
        items=value.items() if type(value) is dict else ((None,v) for v in value)
        for k,v in items:
            if type(value) is dict:
                if type(k) is not str:raise ValueError()
                size+=_json_shape(k,budget-size,depth+1)+1
            size+=_json_shape(v,budget-size,depth+1)+1
            if size>budget:raise ValueError()
        return size
    raise ValueError()

def validate_panel_snapshot(panel):
    try:
        _json_shape(panel,MAX_PANEL_BYTES)
        if type(panel) is not dict or set(panel)!={'v','snapshot','agent_view'}:return 'invalid_envelope'
        if type(panel['v']) is not str or panel['v']!=PANEL_VERSION:return 'invalid_version'
        if type(panel['snapshot']) is not dict or telemetry.validate_snapshot(panel['snapshot'],v4=True) is not None:return 'invalid_snapshot'
        if validate_agent_view(panel['agent_view']) is not None:return 'invalid_view'
        if len(json.dumps(panel,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode())>MAX_PANEL_BYTES:return 'oversize'
        return None
    except Exception:return 'invalid_json'

def build_panel_snapshot(snapshot,agent_view):
    panel={'v':PANEL_VERSION,'snapshot':snapshot,'agent_view':agent_view}
    error=validate_panel_snapshot(panel)
    if error is not None:raise PanelSnapshotError(error) from None
    # Original structure already validated: copying cannot normalize tuples,
    # non-string keys or NaN into a different accepted message.
    return json.loads(json.dumps(panel,ensure_ascii=False,allow_nan=False))

@dataclass(frozen=True)
class PanelSnapshotFacts:
    observed_facts: ObservedFacts=field(default_factory=ObservedFacts)
    agent_view_facts: AgentViewFacts=field(default_factory=AgentViewFacts)
    clocks: AsOfClocks|None=None

def build_panel_snapshot_from_facts(facts,*,snapshot_producer):
    if type(facts) is not PanelSnapshotFacts or type(facts.clocks) is not AsOfClocks or type(snapshot_producer) is not SnapshotProducer:
        raise PanelSnapshotError('invalid_facts')
    try:
        # Reject invalid view BEFORE snapshot reserves a sequence.
        view=build_agent_view_from_facts(facts.agent_view_facts,facts.clocks.now_mono)
        snapshot=snapshot_producer.build_snapshot(facts.observed_facts,facts.clocks)
        return build_panel_snapshot(snapshot,view)
    except Exception:raise PanelSnapshotError('composition_failed') from None
