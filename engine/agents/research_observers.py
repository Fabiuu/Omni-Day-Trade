"""Isolated post-baseline research observations. PREPARATORY NOT ACTIVATED.

Not part of active votes, scoreboard promotion, order sizing or memory retrieval.
Shared provider limits still apply. Extra calls can affect future quota/latency:
this module guarantees no change to the already completed baseline, NOT identical
future scheduling. Runtime activation needs a baseline-priority budget policy.
"""
from __future__ import annotations
import asyncio
import copy
import math
from engine.agents.debate_rounds import MultiRoundDebateAgent
from engine.agents.risk_debate import RiskDebateAgent
from engine.agents.llm import BudgetExceeded

OBSERVER_IDS = ('multiround_debate','risk_debate')
MAX_FRAMES_PER_CYCLE = 2
MAX_CALLS_PER_FRAME = 7

class _FrameClient:
    def __init__(self, inner):
        self.inner=inner
        self.calls=0
    async def complete(self, system, user, model):
        if self.calls>=MAX_CALLS_PER_FRAME:raise BudgetExceeded('observer_frame_budget')
        self.calls+=1
        return await self.inner.complete(system,user,model)

class ResearchObservers:
    """Run the two real modules on copies after baseline cycle has completed.

    Client is shared with baseline so existing HttpLlmClient RPM/day limits are
    authoritative. No separate provider, secrets or background task. Not created
    by startup in this delta: avoiding a hidden change to future quota/latency.
    """
    def __init__(self, client, model, *, timeout_s=5.0):
        if type(timeout_s) not in (int,float) or not math.isfinite(timeout_s) or not 0<timeout_s<=10:
            raise ValueError('invalid_observer_timeout')
        self.client=client
        self.model=model
        self.timeout_s=timeout_s

    async def observe(self, candidate, context):
        client=_FrameClient(self.client)
        modules=(MultiRoundDebateAgent(client,self.model,rounds=1,max_calls=3),
                 RiskDebateAgent(client,self.model,rounds=1,max_calls=4))
        results=[]
        for module in modules:
            before=client.calls
            item={'id':module.name,'status':'unavailable','approve':None,'confidence':None,'calls_used':0}
            try:
                vote=await asyncio.wait_for(module.analyze(copy.deepcopy(candidate),copy.deepcopy(context)),self.timeout_s)
                # Some modules encode provider/quota errors as abstention. Do
                # not report those as an observed negative research verdict.
                if (type(vote.approve) is bool and type(vote.confidence) in (int,float)
                        and math.isfinite(vote.confidence) and 0<vote.confidence<=1):
                    item.update(status='observed',approve=vote.approve,confidence=vote.confidence)
            except Exception:
                pass
            item['calls_used']=client.calls-before
            results.append(item)
        return results

async def record_observations(conn, runner, frames):
    """Bounded output only, no raw rationale/prompts, separate journal kind.

    Each frame binds actual persisted baseline decision+signal IDs. Outcomes are
    not generated here and no claim of hit-rate/calibration is made.
    """
    import json
    from engine.storage.db import log_journal
    for candidate,context,signal_id in frames[:MAX_FRAMES_PER_CYCLE]:
        row=conn.execute('SELECT id,approved,stake FROM decisions WHERE signal_id=? ORDER BY id DESC LIMIT 1',(signal_id,)).fetchone()
        if row is None:continue
        baseline={'decision_id':row[0],'signal_id':signal_id,'approved':bool(row[1]),'stake':row[2]}
        try:
            output=await runner.observe(copy.deepcopy(candidate),copy.deepcopy(context))
        except Exception:
            output=[]
        clean=[]
        for item in output if type(output) is list else []:
            if type(item) is not dict or item.get('id') not in OBSERVER_IDS:continue
            if any(v['id']==item['id'] for v in clean):continue
            state=item.get('status')
            approve=item.get('approve');confidence=item.get('confidence');calls=item.get('calls_used')
            if state not in ('observed','unavailable') or type(calls) is not int or not 0<=calls<=7:continue
            if state=='observed':
                if type(approve) is not bool or type(confidence) not in (int,float) or not math.isfinite(confidence) or not 0<confidence<=1:continue
            else:approve=confidence=None
            clean.append({'id':item['id'],'status':state,'approve':approve,'confidence':confidence,'calls_used':calls})
        for name in OBSERVER_IDS:
            if not any(i['id']==name for i in clean):
                clean.append({'id':name,'status':'unavailable','approve':None,'confidence':None,'calls_used':0})
        log_journal(conn,'research_shadow_comparison',{'v':1,'baseline':baseline,'observers':clean,'measured':False,'order_influence':False})
