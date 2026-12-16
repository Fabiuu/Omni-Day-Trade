// Web-only read adapters. No token, order, account or engine mutation.
import WebSocket from 'ws';
import { recordPanelError } from './panel-errors-server';
export const DERIV_PUBLIC = 'wss://api.derivws.com/trading/v1/options/ws/public';
export const FRED_VIX = 'https://fred.stlouisfed.org/graph/fredgraph.csv?id=VIXCLS';
export const FRED_VIX_SERIES = 'https://fred.stlouisfed.org/series/VIXCLS';
export type MarketItem = { id:string; label:string; source:string; url:string; value:number|null; asOf:number|null; checkedAt:number; state:'observed'|'unavailable'; note:string };
const INDEXES = [['SP500','S&P / US 500','OTC_SPC'],['NASDAQ100','Nasdaq / US Tech 100','OTC_NDX'],['DAX','DAX / Germany 40','OTC_GDAXI'],['NIKKEI225','Nikkei / Japan 225','OTC_N225']];
// Same exponents and normalization as engine/data/stooq_fng.py::_dxy_de.
const EXP:Record<string,number> = {frxEURUSD:-0.576,frxUSDJPY:0.136,frxGBPUSD:-0.119,frxUSDCAD:0.091,frxUSDCHF:0.036};
export function dxyLevel(prices:Record<string,number>):number|null {
  let value=50.14348112;
  for(const [symbol,exponent] of Object.entries(EXP)) { const p=prices[symbol]; if(!Number.isFinite(p)||p<=0)return null; value*=p**(exponent/0.958); }
  return Number.isFinite(value)?value:null;
}
async function derivHistory():Promise<Record<string,{prices:number[];times:number[]}>> {
  return new Promise(resolve=>{
    const out:Record<string,{prices:number[];times:number[]}>={};
    const symbols=[...INDEXES.map(x=>x[2]),...Object.keys(EXP)]; let next=0;
    const socket=new WebSocket(DERIV_PUBLIC,{handshakeTimeout:7000}); let timer:ReturnType<typeof setTimeout>;
    const finish=()=>{clearTimeout(timer);socket.removeAllListeners();socket.on('error',()=>{});socket.close();resolve(out);};
    timer=setTimeout(finish,24000);
    const send=()=>{if(next>=symbols.length){finish();return;}const symbol=symbols[next++];socket.send(JSON.stringify({ticks_history:symbol,end:'latest',count:2,style:'ticks',req_id:next}));};
    socket.on('open',send);socket.on('error',finish);
    socket.on('message',raw=>{try{const r=JSON.parse(raw.toString()); const h=r.history;const symbol=r.echo_req?.ticks_history;
      if(h&&typeof symbol==='string'&&Array.isArray(h.prices)&&Array.isArray(h.times))out[symbol]=h;
      if(r.error?.code==='RateLimit'){finish();return;}if(next>=symbols.length){finish();return;}setTimeout(()=>{if(socket.readyState===WebSocket.OPEN)send();},2000);
    }catch{finish();}});
  });
}
let cache:{expires:number;items:MarketItem[]}|null=null;
let pending:Promise<MarketItem[]>|null=null;
export async function marketSnapshot():Promise<MarketItem[]> {
  const now=Math.floor(Date.now()/1000);if(cache&&cache.expires>now)return cache.items;if(pending)return pending;
  pending=(async()=>{
    const blank=(id:string,label:string,source:string,url:string,note:string):MarketItem=>({id,label,source,url,value:null,asOf:null,checkedAt:now,state:'unavailable',note});
    const items=INDEXES.map(([id,label,s])=>blank(id,label,'Deriv OTC',DERIV_PUBLIC,`${s} · cotacao OTC da Deriv, nao indice oficial spot`));
    const dxy=blank('DXY','DXY aproximado','Deriv · 5 pares',DERIV_PUBLIC,'Sem SEK; so direcao. Nao comparar com DXY oficial.');items.push(dxy);
    const vix=blank('VIX','VIX · medo/estresse','FRED (St. Louis Fed) · VIXCLS · fechamento diario',FRED_VIX_SERIES,'Volatilidade implicita, nao Fear & Greed e nao voto. Serie do St. Louis Fed; fonte primaria Cboe.');items.push(vix);
    const history=await derivHistory();
    const sampledNow=Math.floor(Date.now()/1000);
    for(let i=0;i<INDEXES.length;i++){const h=history[INDEXES[i][2]];const value=h?.prices?.at(-1);const asOf=h?.times?.at(-1);if(typeof value==='number'&&Number.isFinite(value)&&value>0&&typeof asOf==='number'&&sampledNow-asOf>=-2&&sampledNow-asOf<4*86400)Object.assign(items[i],{value,asOf,state:'observed'});}
    const prices:Record<string,number>={};let oldest=sampledNow;let complete=true;
    for(const symbol of Object.keys(EXP)){const h=history[symbol];const p=h?.prices?.at(-1);const t=h?.times?.at(-1);if(typeof p!=='number'||typeof t!=='number'||sampledNow-t>10||sampledNow-t< -2){complete=false;break;}prices[symbol]=p;oldest=Math.min(oldest,t);}
    const level=complete?dxyLevel(prices):null;if(level!==null)Object.assign(dxy,{value:level,asOf:oldest,state:'observed'});
    // FRED daily series. VIX uses FRED as its primary source (Cboe terms do not
    // permit automated third-party use, review 2026-11-30); the others are daily
    // fallbacks. DTWEXBGS is deliberately never substituted for DXY.
    await Promise.all(items.filter(x=>x.state==='unavailable'&&['VIX','SP500','NASDAQ100','NIKKEI225'].includes(x.id)).map(async item=>{
      const series=({VIX:'VIXCLS',SP500:'SP500',NASDAQ100:'NASDAQ100',NIKKEI225:'NIKKEI225'} as Record<string,string>)[item.id];
      const cosd=new Date((now-40*86400)*1000).toISOString().slice(0,10);
      const url=`https://fred.stlouisfed.org/graph/fredgraph.csv?id=${series}&cosd=${cosd}`;
      try{const r=await fetch(url,{signal:AbortSignal.timeout(20000),cache:'no-store'});if(!r.ok)return;const rows=(await r.text()).trim().split(/\r?\n/).slice(1);
        for(let i=rows.length-1;i>=0;i--){const [date,text]=rows[i].split(',');const value=Number(text);const asOf=Date.parse(date+'T00:00:00Z')/1000;if(text!=='.'&&Number.isFinite(value)&&value>0&&now-asOf>=0&&now-asOf<=5*86400){Object.assign(item,{value,asOf,state:'observed',...(item.id==='VIX'?{source:'FRED (St. Louis Fed) · VIXCLS · fechamento diario',url:FRED_VIX_SERIES,note:'Volatilidade implicita, nao Fear & Greed e nao voto. Serie do St. Louis Fed; fonte primaria Cboe.'}:{source:'FRED · reserva diaria',url,note:'Fechamento diario, nao intradiario'})});break;}}
      }catch{/* Explicit unavailable state is retained. */}
    }));
    await Promise.all(items.filter(x=>x.state==='unavailable').map(x=>recordPanelError('WEB_SOURCE_'+x.id,'painel_fontes',`${x.id}: fonte sem dado valido nesta consulta.`,'Verifique a fonte e o horario do mercado. Aguarde o proximo cache (5 min); nao use dado ausente como sinal.')));
    cache={expires:Math.floor(Date.now()/1000)+300,items};return items;
  })();
  try{return await pending;}finally{pending=null;}
}
