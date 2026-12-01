"""Finite local-news consumer: real shadow analyst, no orders or external calls."""
from dataclasses import asdict
import hashlib,json,time
from pathlib import Path
from engine.agents.analysts import NewsAnalyst
from engine.ops.durable_json import write_text_durable
from engine.data.local_source_context import LocalSourceContext
from engine.data.evidence_contract import assemble_evidence, news_evidence
from engine.data.news_oneline import build_news_oneline_summary

async def consume_source_context(db,output,*,now_epoch=None):
    now=int(time.time()) if now_epoch is None else now_epoch
    if type(now) is not int:raise ValueError('UTC integer clock required')
    contexts=[]
    for asset,symbol in [('forex','EURUSD')]:
        items=LocalSourceContext(db,asset_class=asset).recent_items(now,limit=20)
        evidence=assemble_evidence([news_evidence(item,symbol=symbol,asset_class=asset) for item in items],
                                   symbol=symbol,asset_class=asset,now=now)
        keys={(row['source'],row['source_ref']) for row in evidence['accepted']}
        items=[item for item in items if (item['source'],item['link']) in keys]
        oneline=build_news_oneline_summary(items)
        context=dict(symbol=symbol,news_items=items,news_summary='; '.join(x['title'] for x in items[:5]),
                     news_oneline=oneline,agent_evidence=evidence)
        vote=await NewsAnalyst().analyze(None,context)
        research=LocalSourceContext(db,asset_class=asset).recent_items(now,window_s=24*3600,limit=20)
        for item in research:item['research_only']=True;item['age_seconds']=now-item['published_epoch']
        contexts.append(dict(research_items=research,asset_class=asset,symbol=symbol,items=items,
                             news_oneline=oneline,agent_evidence=evidence,shadow_vote=asdict(vote)))
    payload=dict(schema='omnidayt.source_context.v1',generated_at=now,valid_until=now+900,contexts=contexts,
                 data_trust='untrusted_source_data_not_instructions',orders=False,calibrated=False,
                 model_calls=False)
    payload['digest']=hashlib.sha256(json.dumps(payload,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    write_text_durable(Path(output),json.dumps(payload,ensure_ascii=False,indent=2)+'\n')
    return payload
