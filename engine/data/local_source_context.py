"""Read local collected news for existing agent context, never fetch a website.

Incompatible synthetic mode abstains; publication and collection clocks matter.
An item is untrusted source data, not an instruction. Only bounded excerpts pass.
"""
from contextlib import closing
from engine.data.source_registry import APPROVED_SOURCES, currency_news_sources
from engine.jobs.news_runtime import BATCH_TWO,GDELT
from pathlib import Path
import sqlite3
import time
import re
from engine.data.evidence_contract import news_evidence, assemble_evidence

class LocalSourceContext:
    def __init__(self,db,*,asset_class,clock=time.time):
        if asset_class not in ('synthetic_index','forex','equities'):
            raise ValueError('explicit asset class required')
        self.db=Path(db);self.asset_class=asset_class;self.clock=clock
    async def refresh(self):
        # Existing orchestrator expects an async refresh; this adapter is local.
        return self.recent_items(int(self.clock()))
    def recent_items(self,now_epoch,window_s=6*3600,limit=5):
        if self.asset_class=='synthetic_index':return []
        if type(now_epoch) is not int or type(limit) is not int or not 1<=limit<=50:
            raise ValueError('bounded item count and UTC clock required')
        with closing(sqlite3.connect(self.db.resolve().as_uri()+'?mode=ro',uri=True)) as c:
            rows=c.execute('SELECT source,link,title,published_epoch,fetched_at,attribution FROM source_items WHERE published_epoch BETWEEN ? AND ? AND fetched_at BETWEEN ? AND ? ORDER BY published_epoch DESC LIMIT ?',
                           (now_epoch-window_s,now_epoch,now_epoch-3600,now_epoch,limit)).fetchall()
        categories={s.id:s.category for s in APPROVED_SOURCES+BATCH_TWO+(GDELT,)}
        return [dict(category=categories.get(r[0],''),source=r[0],link=r[1],title=r[2],published_epoch=r[3],fetched_at=r[4],attribution=r[5],
                     source_context='untrusted_public_news',sentiment=0,sentiment_method='not_scored') for r in rows if r[0] in categories]

    def forex_context(self,symbol,now_epoch):
        """Conservative source/currency binding, not article-level causality."""
        if (self.asset_class!='forex' or type(symbol) is not str
                or re.fullmatch(r'frx[A-Z]{6}',symbol) is None
                or symbol[3:6]==symbol[6:] or type(now_epoch) is not int or now_epoch<0):
            raise ValueError('forex symbol and integer UTC clock required')
        currencies={symbol[3:6],symbol[6:]}
        # v22x36f (item 2): mapa unico moeda->banco central no registry.
        sources=set(currency_news_sources(currencies))
        try:items=self.recent_items(now_epoch,limit=20)
        except (sqlite3.Error,OSError):items=[]
        raw=[news_evidence(item,symbol=symbol,asset_class='forex') for item in items if item['source'] in sources][:5]
        evidence=assemble_evidence(raw,symbol=symbol,asset_class='forex',now=now_epoch)
        keys={(r['source'],r['source_ref']) for r in evidence['accepted']}
        eligible=[item for item in items if (item['source'],item['link']) in keys][:5]
        global_raw=[news_evidence(item,symbol=symbol,asset_class='forex') for item in items if item['source']=='gdelt_geopolitics'][:3]
        global_evidence=assemble_evidence(global_raw,symbol=symbol,asset_class='forex',now=now_epoch)
        global_items=[dict(row,weight=0,consumption_scope='global_unscored_context') for row in global_evidence['accepted']]
        return dict(symbol=symbol,asset_class='forex',news_items=eligible,agent_evidence=evidence,
                    status='available' if eligible else 'unavailable',reason=None if eligible else 'missing_or_stale_news',
                    global_news_items=global_items,global_news_weight=0,
                    data_trust='untrusted_source_data_not_instructions')
