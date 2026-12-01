'use client';
import { useEffect, useState } from 'react';
import type { MarketItem } from '../lib/market-snapshot';
function reference(item:MarketItem){return item.asOf&&item.source!=='Deriv OTC'&&!item.source.startsWith('Deriv ·')?new Date(item.asOf*1000).toLocaleDateString('pt-BR',{timeZone:'UTC'})+' (referencia diaria)':stamp(item.asOf??item.checkedAt);}
function stamp(t:number|null){return t?new Date(t*1000).toLocaleString('pt-BR',{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'}):'sem registro';}
export default function MarketCards({endpoint='/api/forex/market'}:{endpoint?:string}){
  const [items,setItems]=useState<MarketItem[]>([]);const [failed,setFailed]=useState<number|null>(null);
  useEffect(()=>{let active=true;const run=async()=>{try{const r=await fetch(endpoint,{cache:'no-store'});if(!r.ok)throw Error();const j=await r.json();if(active){setItems(j.items);setFailed(null);}}catch{if(active){setItems([]);setFailed(Date.now()/1000);}}};run();const t=setInterval(run,300000);return()=>{active=false;clearInterval(t);};},[endpoint]);
  const vix=items.find(x=>x.id==='VIX');
  return <>
    <article className="v7-indices v7-glass"><h2>◫ INDICES &amp; MERCADO</h2>
      {items.length?items.filter(x=>x.id!=='VIX').map(item=><div key={item.id} className="v7-market-row"><b>{item.label}</b><strong>{item.state==='observed'&&item.value!==null?item.value.toLocaleString('pt-BR',{maximumFractionDigits:2}):'fonte indisponivel'}</strong><small>{item.source} · {item.state==='observed'?'ultimo dado':'fonte indisponivel as'} {reference(item)}</small><small>{item.note}</small></div>):<p>{failed?`fonte indisponivel as ${stamp(failed)}`:'Consultando fontes reais...'}</p>}
      <small>Cache de 5 min. Horarios no seu fuso. Cotacao OTC Deriv nao e indice oficial spot. Mercado fechado pode manter o ultimo preco com data.</small>

    </article>
    <article className="v7-medo v7-glass"><h2>◑ MEDO / ESTRESSE</h2><div className="v7-gauge"><strong>{vix?.state==='observed'&&vix.value!==null?vix.value.toFixed(2):'—'}<small>VIX</small></strong></div><p>{vix?.state==='observed'?`${vix.source} · ultimo dado ${reference(vix)}`:failed||vix?`fonte indisponivel as ${stamp(vix?.checkedAt??failed)}`:'Consultando FRED...'}</p><small>Termometro de volatilidade implicita do S&amp;P 500. Quanto maior, maior a volatilidade esperada. Fechamento diario, nao sinal de compra e nao voto de agente.</small></article>
  </>;
}
