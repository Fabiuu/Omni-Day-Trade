'use client';
import { useEffect, useState } from 'react';
import ErrosAba from './ErrosAba';
import MarketCards from './MarketCards';
import { haltView } from '../lib/halt-painel';
import { rotuloRobo } from '../lib/frescor-painel';
// v22x22 (decisão registrada): a MESMA UI passa a ler o relay Supabase
// quando a API local nao existe (Vercel) - ultimo trade, votos,
// heartbeat e resultado REAIS; a fiacao e a que a UI v7 reusa.
// v22x28 (escopo UI v7, decisão registrada): candles M15 reais
// (state.json do launcher local; coluna candles do heartbeat no
// relay), faixa de stats da maquete, PARAR TUDO com confirmacao
// (STOP_DONO local / comando HMAC no relay) e card Noticias
// (Fumi/calendario ou "sem dado"). Nada inventa dado.
import { adaptRelayStatus, adaptRelayTrades, adaptRelayCandles, placarBreakeven } from '../lib/relay-painel';
import VERSAO from '../lib/versao';
import { FOREX_PARES, rotuloPar } from '../lib/forex-pares';

type Agent = { id:string; name:string; role:string; status:string; direction:string|null; confidence:number|null; reason_code?:string|null; peso?:number|null };
type Status = { heartbeat_ts_epoch?:number; schema_version:number; symbol:string; conta:string|null; status:string; age_s:number|null; execution_allowed:boolean; source?:string; agents:Agent[];
  tokei:{status:string;block_new_entries:boolean;reason_code:string}; atlas:{status:string;adjustment:number|null;confidence:number|null;calibrated:boolean};
  contrato_aberto_informado?:boolean; estado_robo?:string|null; halt_reason?:string|null; conta_demo_autenticada?:boolean|null; contrato_aberto?:any; ultimo_buy?:any; saldo_demo?:number|null; saldo_demo_ts?:number|null;
  decisoes?:Array<{ts:number;symbol:string;acao:string;motivo:string|null}>|null;
  stake_usd?:string; stake_usd_pendente?:string|null; real_somente_leitura?:boolean; stats_dia_real?:Record<string,number>|null; contrato_aberto_real?:Record<string,unknown>|null;
  // v22x36f (decisão registrada, fila 13:48): bloco 'o que aprendeu' do
  // relay; ausente = secao nao aparece (nunca inventado).
  desempenho?:Record<string,any>|null;acerto_direcional?:{total?:Record<string,any>;aviso?:string}|null;backtest?:Record<string,any>|null;aprendizado?:{features?:Record<string,number>|null;priors_base?:Record<string,Record<string,number>>|null;vol_fatores?:Record<string,number>|null;anti_overfit?:{encolhidos?:Array<{feature:string;w_antes:number;w_depois:number;z:number}>}|null}|null };
type Candle = [number,number,number,number,number];
type StatsDia = { resultado_dia:number|null; trades_dia:number|null; limite_diario:null; parada_automatica:null; wins_dia?:number; losses_dia?:number; wins_total?:number; losses_total?:number };
type CandlesView = { fonte:'local'|'relay'; symbol:string; candles:Candle[]; stats_dia:StatsDia|null; saldo_demo?:number|null; saldo_demo_ts?:number|null; status:string };
const roster = [
  ['favor','Hikari','vote'],['contra','Yami','vote'],['analyst_technical','Kairo','vote'],
  ['analyst_volatility','Raiden','filter'],['analyst_news','Fumi','vote'],['entry_timer','Tokei','gate'],
  ['timemachine','Azathoth','vote'],['analyst_context_score','Atlas','confidence_modifier'],['synthesis','Fogueira','vote'],
  ['multiround_debate','Hibana','vote'],['risk_debate','Mamoru','vote'],
];
const unavailable = roster.map(([id,name,role]) => ({id,name,role,status:'unavailable',direction:null,confidence:null,reason_code:null,peso:null}));
const reasons:Record<string,string>={clear:'Sem bloqueio observado',market_closed:'Mercado fechado',broker_unknown:'Corretora indisponível',calendar_unknown:'Calendário indisponível',high_impact_news:'Notícia High: janela -15/+30 min',inconclusive:'Leitura inconclusiva',official_calendar:'Calendário oficial (ECB/FOMC/BEA): janela de evento',official_calendar_invalid:'Calendário oficial inválido',calendars_unavailable:'Nenhum calendário disponível: entrada bloqueada'};
const percent=(n:number|null|undefined)=>typeof n==='number' ? `${(n*100).toFixed(0)}%` : 'Indisponível';

// f9w (decisão registrada): intervalo por env de build, default 5000
// inalterado; subir reduz RAM/CPU do renderer (medir antes).
const FX_POLL_MS = Number(process.env.NEXT_PUBLIC_PAINEL_POLL_MS) || 5000;

// ui-v7 (ordem explicita ddecisão registrada, relay corroborado 15:12:58;
// arte aprovada 15:13): a ORBITA dos gatos saiu de vez (excecao
// autorizada a regra de nao remover) e a fileira de 11 igual a
// maquete v7 e a UNICA - Hibana e Mamoru no fim, apos a Yami, com
// arte propria em PNG com alpha (recorte circular como na maquete).
// Rotulos por agente seguem a maquete (visual; conteudo do balao
// continua funcional/vivo).

function CandleChart({ candles }: { candles: Candle[] }) {
  // v22x28: candles M15 REAIS (epoch, open, high, low, close), SVG
  // puro. Ultimo fechamento = linha tracejada; NENHUM preco simulado.
  const W = 736, H = 182, padL = 6, padR = 52, padT = 8, padB = 16;
  const n = candles.length;
  if (n === 0) return null;
  const hi = Math.max(...candles.map(c => c[2]));
  const lo = Math.min(...candles.map(c => c[3]));
  const range = hi - lo || 1;
  const x = (i: number) => padL + (i + 0.5) * ((W - padL - padR) / n);
  const y = (p: number) => padT + (1 - (p - lo) / range) * (H - padT - padB);
  const bw = Math.max(2, ((W - padL - padR) / n) * 0.6);
  const last = candles[n - 1][4];
  const t = (e: number) => new Date(e * 1000).toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' });
  const ticks = [0, 0.25, 0.5, 0.75, 1].map(f => lo + f * range);
  return <svg className="v7-candles" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Candles M15 reais">
    {ticks.map((p, i) => <g key={i}>
      <line x1={padL} x2={W - padR} y1={y(p)} y2={y(p)} stroke="#9d6ac022" strokeWidth="1" />
      <text x={W - padR + 4} y={y(p) + 3} fontSize="8" fill="#a7aac5">{p.toFixed(5)}</text>
    </g>)}
    {[0, Math.floor(n / 2), n - 1].map(i => <text key={i} x={x(i)} y={H - 3} fontSize="8" fill="#a7aac5" textAnchor="middle">{t(candles[i][0])}</text>)}
    {candles.map((c, i) => {
      const up = c[4] >= c[1];
      const cor = up ? '#43d17c' : '#ff5d7e';
      const topo = y(Math.max(c[1], c[4]));
      const alt = Math.max(1, Math.abs(y(c[1]) - y(c[4])));
      return <g key={i}>
        <line x1={x(i)} x2={x(i)} y1={y(c[2])} y2={y(c[3])} stroke={cor} strokeWidth="1" />
        <rect x={x(i) - bw / 2} y={topo} width={bw} height={alt} fill={cor} />
      </g>;
    })}
    <line x1={padL} x2={W - padR} y1={y(last)} y2={y(last)} stroke="#d1b9f4" strokeWidth="1" strokeDasharray="5,4" />
    <text x={W - padR + 4} y={y(last) - 4} fontSize="8" fill="#e9e9fa" fontWeight="700">{last.toFixed(5)}</text>
  </svg>;
}

// v22x36d (decisão registrada, encaixe aprovado 09:48): curva do saldo DEMO
// como faixa fina no rodape do card do grafico, com uma marca por
// operacao liquidada (WIN/LOSS/neutro). Só com lucro REAL por trade
// (profit numerico); sem ele, aviso honesto. Ancora no saldo atual
// quando publicado; senao, curva cumulativa a partir de zero.
function BalanceCurve({ ops, saldoAtual }: { ops: Array<{decided_at:number;profit:number;result:string}>; saldoAtual:number|null }) {
  const W=736,H=26,pad=4;
  if(ops.length<2)return <div className="v7-curva v7-curva-vazia">curva do saldo aguardando 2+ operações com lucro real</div>;
  const ord=ops.slice().sort((a,b)=>a.decided_at-b.decided_at);
  const lucros=ord.map(o=>o.profit);
  const total=lucros.reduce((a,b)=>a+b,0);
  const fim=typeof saldoAtual==='number'?saldoAtual:total;
  const pontos=ord.map((o,i)=>{const ac=lucros.slice(0,i+1).reduce((a,b)=>a+b,0);return {x:i,y:fim-(total-ac),r:o.result};});
  const ys=pontos.map(p=>p.y);const ini=fim-total;ys.push(ini);
  const hi=Math.max(...ys),lo=Math.min(...ys),range=hi-lo||1;
  const px=(i:number)=>pad+i*(W-2*pad)/Math.max(1,ord.length-1);
  const py=(v:number)=>pad+(1-(v-lo)/range)*(H-2*pad);
  const path=`M ${px(-1+1)-pad} ${py(ini)} `+pontos.map((p,i)=>`L ${px(i)} ${py(p.y)}`).join(' ');
  return <svg className="v7-curva" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Curva do saldo DEMO">
    <path d={path} fill="none" stroke="#bd8cff" strokeWidth="1.5"/>
    {pontos.map((p,i)=><circle key={i} cx={px(i)} cy={py(p.y)} r="2.6" fill={p.r==='win'?'#43d17c':p.r==='loss'?'#ff5d7e':'#a7aac5'}/>)}
  </svg>;
}

export default function ForexStatusPanel() {
  const [symbol,setSymbol]=useState('frxEURUSD');
  const [history,setHistory]=useState<any>(null);
  const [historyFonte,setHistoryFonte]=useState<'local'|'relay'>('local');
  const [placarTotalRows,setPlacarTotalRows]=useState<Array<Record<string,unknown>>>([]);
  const [nowMs,setNowMs]=useState<number>(()=>Date.now());
  // decisão registrada: ultimo heartbeat visto (hora do 'ultimo sinal').
  const [ultimoSinal,setUltimoSinal]=useState<number|null>(null);
  useEffect(()=>{const t=setInterval(()=>setNowMs(Date.now()),1000);return()=>clearInterval(t);},[]);
  useEffect(()=>{
    let disposed=false;let active:AbortController|null=null;
    async function refresh(){
      active?.abort();active=new AbortController();const controller=active;const timer=setTimeout(()=>controller.abort(),4500);
      try{const response=await fetch('/api/forex/history',{cache:'no-store',signal:controller.signal});
        if(!response.ok)throw new Error('unavailable');const value=await response.json();
        if(value.schema_version!==1||value.conta!=='DEMO'||value.restored!==true||value.live!==false||value.read_only!==true||!Array.isArray(value.operations)||!Array.isArray(value.pending))throw new Error('invalid');
        if(!disposed){setHistory(value);setHistoryFonte('local');setPlacarTotalRows(value.operations as Array<Record<string,unknown>>);}
      }catch{
        // v22x22: sem API local (Vercel), o historico vem do relay
        // (odt_trades: resultado REAL da corretora em DEMO).
        try{const rr=await fetch('/api/forex/relay/trades?limit=50',{cache:'no-store',signal:controller.signal});
          if(!rr.ok)throw new Error('unavailable');const rows=await rr.json();
          const value=adaptRelayTrades(rows,symbol);
          if(!value)throw new Error('invalid');
          if(!disposed){setHistory(value);setHistoryFonte('relay');setPlacarTotalRows(rows as Array<Record<string,unknown>>);}
        }catch{if(!disposed)setHistory(null);}
      }finally{clearTimeout(timer);}
    }
    const visivel=()=>{if(!document.hidden)refresh();};
    document.addEventListener('visibilitychange',visivel);
    refresh();const interval=setInterval(()=>{if(!document.hidden)refresh();},FX_POLL_MS);
    return()=>{disposed=true;active?.abort();clearInterval(interval);document.removeEventListener('visibilitychange',visivel);};
  },[]);
  // v22x36c (assistente): erros recentes do motor no painel. Fonte:
  // /api/forex/relay/erros (odt_erros, escrito pelo relay do motor).
  // Sem a rota (export local) ou falha: aviso honesto, nada inventado.
  const [erros,setErros]=useState<any[]|null>(null);
  const [errosModo,setErrosModo]=useState<string|null>(null);
  useEffect(()=>{
    let disposed=false;
    async function refreshErros(){
      try{
        const r=await fetch('/api/forex/relay/erros?limit=5',{cache:'no-store'});
        if(!r.ok)throw new Error('unavailable');
        const rows=await r.json();
        if(!Array.isArray(rows))throw new Error('invalid');
        if(!disposed){setErros(rows);setErrosModo(r.headers.get('X-Erros-Modo'));}
      }catch{if(!disposed)setErros(null);}
    }
    refreshErros();const t=setInterval(refreshErros,FX_POLL_MS);
    return()=>{disposed=true;clearInterval(t);};
  },[]);
  const [data,setData]=useState<Status|null>(null);
  const [connection,setConnection]=useState('Conectando');
  const [candlesView,setCandlesView]=useState<CandlesView|null>(null);
  // v22x28 (decisão registrada): PARAR TUDO = decisão registrada. Local: cria
  // STOP_DONO via ponte dedicada; Vercel: comando HMAC na fila do
  // relay. SEMPRE com confirmacao antes; resposta honesta do resultado.
  const [confirmStop,setConfirmStop]=useState(false);
  const [stopMsg,setStopMsg]=useState<string|null>(null);
  const [stopRealErro,setStopRealErro]=useState(false);
  const [stopBusy,setStopBusy]=useState(false);
  async function pararTudo(ehRelay:boolean){
    setStopBusy(true);setStopMsg(null);setStopRealErro(false);
    try{
      if(ehRelay){
        const r=await fetch('/api/forex/relay/command',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({kind:'stop',payload:{origin:'painel-v7'}})});
        const j=await r.json().catch(()=>({}));
        setStopMsg(r.ok?'Comando STOP enfileirado no relay (HMAC). O motor Windows executa no próximo polling.':('Falha ao enfileirar: '+(j.detail||r.status)));
      }else{
        const r=await fetch('/api/forex/stop',{method:'POST'});
        const j=await r.json().catch(()=>({}));
        if(!r.ok&&j.real_nao_confirmado){
          setStopRealErro(true);
          setStopMsg('REAL NÃO CONFIRMADO DESLIGADO. '+(j.stop_file_written?'STOP_DONO criado (o motor para), mas ':'')+'o desligamento do REAL falhou ('+(j.real_desativado||'erro')+'). Confira a config REAL antes de seguir.');
        }else{
          setStopMsg(r.ok?'STOP_DONO criado. O launcher para no próximo ciclo (<=5s).':('Parada local indisponível: '+(j.detail||r.status)));
        }
      }
    }catch{setStopMsg('Sem conexão com a rota de parada.');}
    finally{setStopBusy(false);setConfirmStop(false);}
  }
  // v22x36d (decisão registrada item 1): PAUSAR/RETOMAR = pausa NORMAL,
  // botao separado do PARAR TUDO (que segue sendo a emergencia com
  // STOP_DONO e confirmacao). Pausa nao interrompe contrato aberto;
  // retomar e imediato, sem rito de emergencia.
  // v22x36f (registroitem 1): Valor da entrada. Mesmo campo
  // no PC e na Vercel: o valor vai como STRING; a Deriv valida min/max
  // antes de ativar (pendente aparece ate la); DEMO muda direto, REAL
  // segue so por clique humano (motor DEMO-locked).
  const [stakeInput,setStakeInput]=useState('');
  const [stakeBusy,setStakeBusy]=useState(false);
  const [btGrafico,setBtGrafico]=useState(false);
  const [btBusy,setBtBusy]=useState(false);
  const [btMsg,setBtMsg]=useState('');
  async function rodarBacktest(){
    setBtBusy(true);setBtMsg('');
    try{
      const r=await fetch('/api/forex/relay/command',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({kind:'backtest',payload:{grafico:btGrafico?'1':'0'}})});
      setBtMsg(r.ok?'Backtest pedido. O progresso aparece abaixo.':'Não foi possível pedir o backtest agora.');
    }catch{setBtMsg('Não foi possível pedir o backtest agora.');}
    finally{setBtBusy(false);}
  }
  async function salvarStake(ehRelay:boolean){
    setStakeBusy(true);setStopMsg(null);
    const valor=stakeInput.trim().replace(',','.');
    try{
      if(ehRelay){
        const r=await fetch('/api/forex/relay/command',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({kind:'set_stake',payload:{stake_usd:valor}})});
        const j=await r.json().catch(()=>({}));
        setStopMsg(r.ok?'Valor da entrada enviado ao motor. A corretora valida o mínimo/máximo antes de ativar.':('Falha ao enfileirar: '+(j.detail||r.status)));
      }else{
        const r=await fetch('/api/forex/stake',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({stake_usd:valor})});
        const j=await r.json().catch(()=>({}));
        setStopMsg(r.ok?'Valor da entrada enviado ao motor. A corretora valida o mínimo/máximo antes de ativar.':('Rota local indisponível: '+(j.detail||r.status)));
      }
    }catch{setStopMsg('Sem conexão com a rota de valor da entrada.');}
    finally{setStakeBusy(false);}
  }
  const [pauseBusy,setPauseBusy]=useState(false);
  const [lastPause,setLastPause]=useState<{kind:string;ts:number;ack:boolean;ack_result:string|null}|null>(null);
  useEffect(()=>{let active=true;async function read(){try{const r=await fetch('/api/forex/relay/command',{cache:'no-store'});if(!r.ok)return;const j=await r.json();const row=j.commands?.find((x:any)=>x.kind==='pause'||x.kind==='unpause');if(active)setLastPause(row??null);}catch{}}read();const t=setInterval(read,15000);return()=>{active=false;clearInterval(t);};},[]);
  async function pausarRetomar(ehRelay:boolean,pausado:boolean){
    setPauseBusy(true);setStopMsg(null);
    const acao=pausado?'unpause':'pause';
    try{
      if(ehRelay){
        const r=await fetch('/api/forex/relay/command',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({kind:acao,payload:{origin:'painel-v7'}})});
        const j=await r.json().catch(()=>({}));
        if(r.ok)setLastPause({kind:acao,ts:j.ts??Math.floor(Date.now()/1000),ack:false,ack_result:null});
        setStopMsg(r.ok?(pausado?'Comando RETOMAR enfileirado no relay (HMAC). O motor Windows remove a pausa no próximo polling.':'Comando PAUSAR enfileirado no relay (HMAC). O motor Windows para de abrir operações novas no próximo polling.'):('Falha ao enfileirar: '+(j.detail||r.status)));
      }else{
        const r=await fetch('/api/forex/pause',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({acao})});
        const j=await r.json().catch(()=>({}));
        setStopMsg(r.ok?(pausado?'Pausa removida. O launcher retoma na próxima borda de 15 min.':'Pausa normal criada. O launcher não abre operações novas enquanto ela durar.'):('Pausa local indisponível: '+(j.detail||r.status)));
      }
    }catch{setStopMsg('Sem conexão com a rota de pausa.');}
    finally{setPauseBusy(false);}
  }
  useEffect(()=>{
    let disposed=false; let active:AbortController|null=null;
    async function refresh(){
      active?.abort();active=new AbortController();const control=active;
      const timer=setTimeout(()=>control.abort(),4500);
      // v22x12 (decisão registrada): o painel da direita segue o runner
      // CONTINUO (cycle-log real, /api/continuo/status); sem ele, cai
      // para o journal do ensaio (/api/forex/status). Mesma validacao.
      // v22x36a (decisão registrada): build com NEXT_PUBLIC_PAINEL_FONTE=relay
      // (Vercel) pula as fontes LOCAIS (/api/continuo/status e
      // /api/forex/status - proxy de motor que nao existe na Vercel e
      // queimava o orcamento de 4,5s) e le DIRETO do relay Supabase.
      // Sem a env (painel local do PC) o comportamento e o de sempre.
      const soRelay = process.env.NEXT_PUBLIC_PAINEL_FONTE === 'relay';
      try {
        let value:any=null;let fonte='';
        if(!soRelay){
        try{const r0=await fetch(`/api/continuo/status?symbol=${symbol}`,{cache:'no-store',signal:control.signal});
          if(r0.ok){const v0=await r0.json();
            if(v0.schema_version===1&&v0.symbol===symbol&&Array.isArray(v0.agents)&&v0.agents.length===11&&(v0.conta===null||v0.conta==='DEMO')){value=v0;fonte='Contínuo DEMO · votos reais';}}}catch{}
        }
        if(!value){
          // v22x22: relay Supabase (Vercel) ANTES do journal local -
          // carrega os votos REAIS do continuo Windows.
          try{const [r1,r2]=await Promise.all([
            fetch('/api/forex/relay/status',{cache:'no-store',signal:control.signal}),
            fetch('/api/forex/relay/trades?limit=50',{cache:'no-store',signal:control.signal})]);
            if(r1.ok&&r2.ok){const sj=await r1.json();const tj=await r2.json();
              const v2=adaptRelayStatus(sj,tj,symbol,Date.now()/1000);
              if(v2&&v2.schema_version===1&&v2.agents.length===11){value=v2;setUltimoSinal(p=>(p===null||v2.heartbeat_ts_epoch>p)?v2.heartbeat_ts_epoch:p);fonte=v2.status==='observed'?'Relay DEMO · votos reais (heartbeat vivo)':'Relay DEMO · ultimo registro';
                // v22x28: candles/stats do MESMO heartbeat.
                const cv=adaptRelayCandles(sj,symbol);
                if(!disposed)setCandlesView(cv?{fonte:'relay',symbol,candles:cv.candles,stats_dia:cv.stats_dia,status:v2.status}:null);}}}catch{}}
        if(!value&&!soRelay){const response=await fetch(`/api/forex/status?symbol=${symbol}`,{cache:'no-store',signal:control.signal});
          if(!response.ok)throw new Error('unavailable');
          const v1=await response.json();
          if(v1.schema_version!==1||v1.symbol!==symbol||!Array.isArray(v1.agents)||v1.agents.length!==11||v1.conta!==null&&v1.conta!=='DEMO')throw new Error('invalid');
          value=v1;fonte='Fonte local conectada';}
        if(!disposed){setData(value);setConnection(fonte);}
      }catch{if(!disposed){setData(null);setConnection('Sem conexão. Reconectando');}}
      finally{clearTimeout(timer);}
    }
    const visivel=()=>{if(!document.hidden)refresh();};
    document.addEventListener('visibilitychange',visivel);
    setData(null);setConnection('Conectando');refresh();
    const interval=setInterval(()=>{if(!document.hidden)refresh();},FX_POLL_MS);
    return()=>{disposed=true;active?.abort();clearInterval(interval);document.removeEventListener('visibilitychange',visivel);};
  },[symbol]);
  // v22x28: candles locais (state.json do launcher) - efeito proprio;
  // so consulta quando o status NAO veio do relay (relay ja trouxe os
  // candles no heartbeat acima). Ausente/velho = "sem dado".
  useEffect(()=>{
    if(data?.source==='relay')return;
    let disposed=false;const control=new AbortController();const timer=setTimeout(()=>control.abort(),4000);
    fetch(`/api/forex/candles?symbol=${symbol}`,{cache:'no-store',signal:control.signal})
      .then(r=>{if(!r.ok)throw new Error('unavailable');return r.json();})
      .then(v=>{if(disposed)return;
        if(v.schema_version===1&&Array.isArray(v.candles)){setCandlesView({fonte:'local',symbol,candles:v.candles,stats_dia:v.stats_dia??null,saldo_demo:typeof v.saldo_demo==='number'?v.saldo_demo:null,saldo_demo_ts:typeof v.saldo_demo_ts==='number'?v.saldo_demo_ts:null,status:v.status==='observed'?'observed':'stale'});}
        else setCandlesView(null);})
      .catch(()=>{if(!disposed)setCandlesView(null);})
      .finally(()=>clearTimeout(timer));
    return()=>{disposed=true;control.abort();clearTimeout(timer);};
  },[symbol,data]);
  // ui-v7 (decisão registrada): ordem visual da fileira EXATAMENTE como a
  // maquete v7: Hikari, Kairo, Raiden, Tokei, Fogueira, Fumi,
  // Azathoth, Atlas, Yami, Hibana, Mamoru (so exibicao).
  const ORDEM_V7=['favor','analyst_technical','analyst_volatility','entry_timer','synthesis','analyst_news','timemachine','analyst_context_score','contra','multiround_debate','risk_debate'];
  const agents=(data?.agents||unavailable).slice().sort((a,b)=>ORDEM_V7.indexOf(a.id)-ORDEM_V7.indexOf(b.id));
  const observed=data?.status==='observed';
  const voters=agents.filter(a=>a.role==='vote');
  const call=voters.filter(a=>observed&&a.status==='observed'&&a.direction==='CALL').length;
  const put=voters.filter(a=>observed&&a.status==='observed'&&a.direction==='PUT').length;
  // v22x36f (fila Driver item 3): 8 votantes de direcao (Raiden fora,
  // e filtro); indisponiveis = votantes sem CALL/PUT observado.
  const missing=8-call-put;
  const art:Record<string,string>={Hikari:'hikari',Yami:'yami',Kairo:'kairo',Raiden:'raiden',Fumi:'fumi',Tokei:'tokei',Azathoth:'azathoth',Atlas:'atlas',Fogueira:'fogueira',Hibana:'hibana',Mamoru:'mamoru'};
  // v22x23 (decisão registrada): no caminho relay os rotulos vem SO do
  // heartbeat (estado_robo/conta_demo_autenticada/contrato_aberto);
  // campo ausente = 'sem dado do relay', NUNCA bloqueado/pausado.
  const ehRelay=data?.source==='relay';
  const estadoRobo=ehRelay?(data?.estado_robo??null):null;
  const haltInfo=haltView(observed?estadoRobo:null,data?.halt_reason);
  const pauseFromCommand=!!lastPause&&lastPause.kind==='pause'&&(lastPause.ts>(data?.heartbeat_ts_epoch??0)||!['operando','pausado','halt'].includes(data?.estado_robo??''));
  const offerResume=!haltInfo&&((observed&&data?.estado_robo==='pausado')||pauseFromCommand);
  const roboRotulo=estadoRobo==='operando'?'OPERANDO':estadoRobo==='pausado'?'PAUSADO':estadoRobo==='halt'?'HALT':ehRelay?'AGUARDANDO DADOS':null;
  // decisão registrada: sem dado ou heartbeat velho = SEM CONEXAO, nunca estado velho.
  const rotRobo=rotuloRobo({temDado:data!==null,ehRelay,vivo:observed,estado:estadoRobo,execucaoPermitida:data?.execution_allowed,ultimoSinalEpoch:ehRelay&&typeof (data as any)?.heartbeat_ts_epoch==='number'?(data as any).heartbeat_ts_epoch:ultimoSinal});
  const derivRotulo=ehRelay?(data?.conta_demo_autenticada===true?'DEMO autenticada (relay)':data?.conta_demo_autenticada===false?'DEMO sem saldo confirmado':'Sem dado do relay'):'Não comprovado (readonly)';
// ui-v7: rotulos visuais por agente, iguais a maquete v7.
const ROTULO: Record<string,string> = {Hikari:'Favor',Kairo:'Analista técnico',Raiden:'Volatilidade',Tokei:'Timing de entrada',Fogueira:'Síntese',Fumi:'Notícias',Azathoth:'Time Machine · Monte Carlo',Atlas:'Contexto agregado',Yami:'Contra',Hibana:'Debate em rodadas',Mamoru:'Defesa em rodadas'};

  // v22x28: stats da faixa (maquete v7). Fonte unica de resultado/
  // trades = stats_dia (state.json local ou heartbeat relay); saldo,
  // limite diario e parada automatica NAO tem fonte real = "sem dado".
  const stats=candlesView?.stats_dia??null;
  // v22x29 (decisão registrada): Saldo Atual = saldo DEMO real. Relay:
  // coluna saldo_demo do heartbeat (saldo.json ou balance_after do
  // recibo). Local: saldo_demo do state.json do launcher. Ausente ou
  // stale = 'sem dado'.
  const saldo=(ehRelay?(observed&&typeof data?.saldo_demo==='number'?data.saldo_demo:null):(candlesView?.status==='observed'&&typeof candlesView?.saldo_demo==='number'?candlesView.saldo_demo:null));
  // pacote 7 (decisao do usuario 30/11): ultimo saldo conhecido COM horario;
  // cor de antigo se passar de 10 min. So exibicao.
  const saldoTs=(ehRelay?(typeof data?.saldo_demo_ts==='number'?data.saldo_demo_ts:null):(typeof candlesView?.saldo_demo_ts==='number'?candlesView.saldo_demo_ts:null));
  const saldoAntigo=saldo!==null&&saldoTs!==null&&(Date.now()/1000-saldoTs)>600;
  const saldoHora=saldoTs!==null?new Date(saldoTs*1000).toLocaleTimeString('pt-BR',{hour:'2-digit',minute:'2-digit'}):null;
  const payoutAtual=(()=>{const c=data?.contrato_aberto;const b=data?.ultimo_buy;
    const p=(c&&typeof c.payout==='number')?c.payout:(b&&typeof b.payout==='number')?b.payout:null;
    return (ehRelay&&!observed)?null:p;})();
  const money=(v:number)=>`${v<0?'-':''}$${Math.abs(v).toFixed(2)}`;
  const candlesDoSimbolo=(candlesView&&candlesView.symbol===symbol&&candlesView.status==='observed')?candlesView.candles:[];
  const ultimoClose=candlesDoSimbolo.length?candlesDoSimbolo[candlesDoSimbolo.length-1][4]:null;
  const fumi=agents.find(a=>a.id==='analyst_news');
  const fumiObs=observed&&fumi?.status==='observed';
  const tokeiObs=observed&&data?.tokei.status==='observed';
  // v22x36d (decisão registrada): atraso do feed = agora - fim do ultimo
  // candle M15. Sem candle observado = sem texto (nada inventado).
  // Curva do saldo: operacoes liquidadas com lucro real na janela
  // que o relay publica para o par em exibicao (a fila e por par).
  // Sem lucro numerico a curva avisa (v22x36d: profit no PATCH).
  const curveOps=(history?.operations||[]).filter((r:any)=>typeof r.profit==='number'&&typeof r.decided_at==='number').map((r:any)=>({decided_at:r.decided_at,profit:r.profit,result:r.result}));
  // placar breakeven (so tela, leitura do odt_trades; zero motor): por par E total
  const placarPar=placarBreakeven(((history?.operations||[]) as Array<Record<string,unknown>>).filter((r)=>r.symbol===symbol));
  const placarTotal=placarBreakeven(placarTotalRows);
  const feedAtrasoTxt=(()=>{if(!candlesDoSimbolo.length)return null;const fim=candlesDoSimbolo[candlesDoSimbolo.length-1][0]+900;const s=Math.max(0,Math.floor(nowMs/1000-fim));return s<90?`há ${s}s`:`há ${Math.floor(s/60)} min`;})();
  // Aviso Tokei com previsao de retorno quando o motor publica
  // until_epoch (v22x36d); ausente = so o motivo (honesto).
  const tokeiVolta=(()=>{const u=(data?.tokei as any)?.until_epoch;if(!tokeiObs||!data?.tokei.block_new_entries||typeof u!=='number')return null;const s=u-Math.floor(nowMs/1000);return s>0?`volta em ${Math.max(1,Math.ceil(s/60))} min`:'liberação iminente';})();

  return <section className="v7" aria-label="Omni Day Trade, painel Forex">
    <div className="v7-stage"><div className="v7-art" aria-hidden="true"/>
    <div className="v7-screen">
      <header className="v7-top"><div className="v7-brand"><img className="v7-brand-icon" src="/apple-touch-icon.png" alt=""/><div><b>Omni Day Trade</b><small>Trade · Analyze · Evolve</small></div></div><div className="v7-tabs"><span className="active">Opções Binárias<small>Forex · 15 min</small></span></div><div className="v7-modes"><button type="button" disabled className={rotRobo.semConexao?'v7-semconexao':undefined} title="Estado real do motor.">{rotRobo.texto}</button><span>DEMO</span><button type="button" disabled title="REAL somente visível, não disponível para ativação">REAL</button>{!haltInfo&&<button type="button" className="v7-pausa" disabled={pauseBusy} onClick={()=>pausarRetomar(ehRelay,offerResume)} title="Pausa normal: para de abrir operações novas sem acionar a emergência (STOP_DONO). Reversível com RETOMAR.">{pauseBusy?'Enviando…':offerResume?'▶ RETOMAR':'⏸ PAUSAR'}</button>}<button type="button" className="v7-parar" onClick={()=>{setStopMsg(null);setConfirmStop(true);}} title="PARAR TUDO: decisão registrada. Local cria STOP_DONO; na Vercel enfileira comando HMAC stop no relay. Sempre com confirmação.">■ PARAR TUDO</button><a className="v7-gear" href="/config" title="Configurações: conexões, chaves de IA, painel remoto e alertas. Reabre a Configuração Inicial a qualquer momento.">⚙</a></div></header>
      <div className="v7-stats v7-glass"><div title="Saldo da conta DEMO"><small>Saldo Atual</small><b className={saldoAntigo?'v7-saldo-antigo':undefined} style={saldoAntigo?{opacity:0.6}:undefined}>{saldo!==null?`$${saldo.toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2})}`:'sem dado'}</b>{saldo!==null&&saldoHora!==null&&<small className="v7-saldo-hora">{saldoAntigo?'antigo · ':''}atualizado às {saldoHora}</small>}</div><div><small>Payout Atual</small><b>{payoutAtual!==null?payoutAtual.toFixed(2):'sem dado'}</b></div><div><small>Resultado do Dia</small><b>{stats&&stats.resultado_dia!==null?money(stats.resultado_dia):'sem dado'}</b></div><div><small>Trades do Dia</small><b>{stats&&stats.trades_dia!==null?`${stats.trades_dia} trades`:'sem dado'}</b></div><div><small>Placar do Dia</small><b>{stats&&typeof stats.wins_dia==='number'&&typeof stats.losses_dia==='number'?`${stats.wins_dia} WIN · ${stats.losses_dia} LOSS`:'sem dado'}</b></div><div><small>Total · acerto</small><b>{stats&&typeof stats.wins_total==='number'&&typeof stats.losses_total==='number'?(stats.wins_total+stats.losses_total>0?`${stats.wins_total} WIN · ${stats.losses_total} LOSS · ${(100*stats.wins_total/(stats.wins_total+stats.losses_total)).toFixed(1)}%`:'sem trades liquidados'):'sem dado'}</b></div><div title="Taxa de acerto do par vs breakeven da corretora (1/(payout/stake) médio). Taxa histórica não é garantia."><small>Breakeven · par</small><b>{placarPar.winrate!==null&&placarPar.breakeven!==null?`acerto ${(100*placarPar.winrate).toFixed(1)}% · alvo ${(100*placarPar.breakeven).toFixed(1)}% · ${placarPar.edge!==null&&placarPar.edge>=0?'+':''}${placarPar.edge!==null?(100*placarPar.edge).toFixed(1):'0.0'} pp`:'sem dado'}</b></div><div title="Taxa de acerto de todos os pares vs breakeven da corretora (1/(payout/stake) médio). Taxa histórica não é garantia."><small>Breakeven · total</small><b>{placarTotal.winrate!==null&&placarTotal.breakeven!==null?`acerto ${(100*placarTotal.winrate).toFixed(1)}% · alvo ${(100*placarTotal.breakeven).toFixed(1)}% · ${placarTotal.edge!==null&&placarTotal.edge>=0?'+':''}${placarTotal.edge!==null?(100*placarTotal.edge).toFixed(1):'0.0'} pp`:'sem dado'}</b></div><div title="Sem limite de perda diaria em DEMO"><small>Limite Diário</small><b>sem limite</b></div><div title="Parada automática desligada em DEMO"><small>Parada Automática</small><b>desligada</b></div></div>
      <aside className="v7-score v7-glass"><h2>♧ PLACAR DOS AGENTES</h2><div className="v7-vote call"><span>● CALL</span><b>{call}<small>de 8 · entrada forçada</small></b></div><div className="v7-vote put"><span>● PUT</span><b>{put}<small>de 8 · entrada forçada</small></b></div><div className="v7-vote absent"><span>● Indisponíveis</span><b>{missing}<small>de 8</small></b></div>{data?.real_somente_leitura&&<div className="v7-openop" role="status"><b>CONTA REAL · SOMENTE LEITURA</b><span>Liquidando contrato REAL aberto. Nenhuma compra nova na conta REAL sem clique. Volta sozinho para DEMO.</span></div>}<div className="v7-score-foot">{ehRelay&&lastPause&&<small>Ultimo pedido: {lastPause.kind==='pause'?'PAUSAR':'RETOMAR'} · {lastPause.ack?'PC respondeu':'aguardando ack'}. Pedido nao substitui estado publicado.</small>}<span>Confiança consolidada</span><b>{observed?percent(data?.atlas.confidence):'aguardando'}</b><small>Ajuste Atlas: {observed&&data?.atlas.status==='observed'?`${((data.atlas.adjustment||0)*100).toFixed(1)} pp`:'aguardando'} · não calibrado.<br/>Tokei e Atlas não votam · Raiden é filtro.</small></div>
      <div className="v7-score-foot">{ehRelay&&lastPause&&<small>Ultimo pedido: {lastPause.kind==='pause'?'PAUSAR':'RETOMAR'} · {lastPause.ack?'PC respondeu':'aguardando ack'}. Pedido nao substitui estado publicado.</small>}<span>Valor da entrada</span><b>US$ {data?.stake_usd??'1'}{data?.stake_usd_pendente?` · validando US$ ${data.stake_usd_pendente}`:''}</b><small>A corretora valida o mínimo/máximo antes de ativar. Em DEMO muda direto.<br/><input value={stakeInput} onChange={(e)=>setStakeInput(e.target.value)} placeholder="1.00" inputMode="decimal" aria-label="Valor da entrada em dólares" style={{width:'72px',marginRight:'6px',background:'rgba(255,255,255,.06)',border:'1px solid rgba(255,255,255,.18)',borderRadius:'6px',color:'inherit',padding:'3px 6px'}}/><button type="button" disabled={stakeBusy||!/^[0-9]{1,6}([.,][0-9]{1,2})?$/.test(stakeInput.trim())} onClick={()=>salvarStake(ehRelay)} style={{background:'rgba(255,255,255,.08)',border:'1px solid rgba(255,255,255,.2)',borderRadius:'6px',color:'inherit',padding:'3px 10px',cursor:'pointer'}}>{stakeBusy?'Enviando…':'Salvar'}</button></small></div></aside>
      <article className="v7-chart v7-glass"><div className="v7-chart-head"><label><select aria-label="Par Forex" value={symbol} onChange={event=>setSymbol(event.target.value)}>{FOREX_PARES.map(par=><option key={par} value={par}>{rotuloPar(par)}</option>)}</select></label><span>15m</span>{ultimoClose!==null&&<b className="v7-lastclose">{ultimoClose.toFixed(5)}</b>}<span className="v7-source" role="status">{connection}{ehRelay&&observed?(data?.conta_demo_autenticada===true?' · token ok':data?.conta_demo_autenticada===false?' · token sem confirmação':''):''}{feedAtrasoTxt?` · feed ${feedAtrasoTxt}`:''}</span></div><div className="v7-plot">{haltInfo&&<div className="v7-halt-minimal" role="alert"><b>HALT: {haltInfo.cause}</b><span>Próximo passo: {haltInfo.next}</span></div>}{candlesDoSimbolo.length?<CandleChart candles={candlesDoSimbolo}/>:<div className="v7-empty"><span>◈</span><b>Gráfico em preparação</b><p>{candlesView?.status==='stale'?'Aguardando novos candles.':'Aguardando os primeiros candles do motor.'}</p><small>Aguardando os candles reais do motor. Assim que o primeiro registro chegar, o gráfico aparece aqui.</small></div>}</div><BalanceCurve ops={curveOps} saldoAtual={saldo}/><div className="v7-chart-foot"><span>{ehRelay?'Ordens DEMO executadas pelo motor':'Sem envio de ordens'}</span><span>Entrada · 15 minutos · Tokei: {tokeiObs?(data?.tokei.block_new_entries?'BLOQUEADO':'LIVRE'):'aguardando leitura'}</span><span className="v7-status-robo">{ehRelay?(roboRotulo||'AGUARDANDO DADOS'):'BLOQUEADO'}</span></div></article>
      <aside className="v7-history v7-glass"><h2>◴ HISTÓRICO RESTAURADO</h2>{ehRelay&&<small>Última operação: {data?.ultimo_buy?.contract_id||'aguardando'}</small>}{history&&(()=>{const abRelay=ehRelay?data?.contrato_aberto:null;const aberta=history.pending.filter((r:any)=>r.symbol===symbol&&typeof r.expiry_ms==='number')[0];
      if(abRelay&&typeof abRelay.contract_id==='number'){const venc=typeof abRelay.vencimento==='number'?abRelay.vencimento*1000:null;return <div className="v7-openop"><b>OPERAÇÃO ABERTA · DEMO real (relay)</b><span>{String(abRelay.symbol||symbol).replace('frx','')} · {abRelay.direction||'Sem direção'} · contrato {abRelay.contract_id}{typeof abRelay.stake==='number'?` · $${abRelay.stake.toFixed(2)}`:''}{typeof abRelay.payout==='number'?` · payout ${abRelay.payout.toFixed(2)}`:''}</span><strong>{venc?(venc>nowMs?`expira em ${Math.floor((venc-nowMs)/60000)}:${String(Math.floor(((venc-nowMs)%60000)/1000)).padStart(2,'0')}`:'aguardando liquidação'):'vencimento aguardando'}</strong></div>;}
      if(ehRelay)return <div className="v7-openop muted"><b>OPERAÇÃO ABERTA</b><span>{data?.contrato_aberto_informado?'Nenhuma pendente neste par.':'Sem dado do relay.'}</span></div>;
      return aberta?<div className="v7-openop"><b>OPERAÇÃO ABERTA · hipotética local</b><span>{aberta.symbol.replace('frx','')} · {aberta.direction||'Sem direção'}</span><strong>{aberta.expiry_ms>nowMs?`expira em ${Math.floor((aberta.expiry_ms-nowMs)/60000)}:${String(Math.floor(((aberta.expiry_ms-nowMs)%60000)/1000)).padStart(2,'0')}`:'aguardando liquidação local'}</strong></div>:<div className="v7-openop muted"><b>OPERAÇÃO ABERTA</b><span>Nenhuma pendente neste par.</span></div>;})()}{ehRelay&&(()=>{const ds=Array.isArray(data?.decisoes)?data.decisoes:[];return <div className="v7-diario"><b>◷ DIÁRIO AO VIVO</b>{ds.length===0?<small>aguardando publicação do motor (decisões e recusas)</small>:ds.slice(0,4).map((d:any,i:number)=><span className="v7-diario-row" key={i}>{typeof d.ts==='number'?new Date(d.ts*1000).toLocaleTimeString('pt-BR',{hour:'2-digit',minute:'2-digit'}):'--:--'} · {String(d.symbol||'--').replace('frx','')} · {d.acao||'sem ação'}{d.motivo?` · ${d.motivo}`:''}</span>)}</div>;})()}{history?<><small>{historyFonte==='relay'?'conta=DEMO · resultado real da corretora via relay':'conta=DEMO · hipotético · local'}<br/>{historyFonte==='relay'?'Votos e resultado do motor Windows.':'Não é resultado de contrato da corretora.'}</small><div className="v7-history-list">{history.pending.filter((r:any)=>r.symbol===symbol).slice(0,2).map((r:any,i:number)=><div className="v7-history-row" key={'pending'+i}><b>PENDENTE</b><span>{r.symbol.replace('frx','')} · {r.direction||'Sem direção'}</span></div>)}{history.operations.filter((r:any)=>r.symbol===symbol).slice(0,3).map((r:any)=><div className="v7-history-row" key={r.operation_id}><b>{historyFonte==='relay'?({win:'WIN DEMO',loss:'LOSS DEMO',neutral:'NEUTRO',unavailable:'INDISPONÍVEL'} as Record<string,string>)[r.result]||'PENDENTE':({win:'WIN HIPOTÉTICO',loss:'LOSS HIPOTÉTICO',neutral:'NEUTRO',unavailable:'INDISPONÍVEL'} as Record<string,string>)[r.result]||'PENDENTE'}</b><span>{r.symbol.replace('frx','')} · {r.direction}{typeof r.stake==='number'?` · $${r.stake.toFixed(2)}`:''}{typeof r.payout==='number'?` · payout ${r.payout.toFixed(2)}`:''} · {typeof r.profit==='number'?r.profit.toFixed(2)+' USD':'Lucro indisponível'}</span></div>)}{!history.pending.some((r:any)=>r.symbol===symbol)&&!history.operations.some((r:any)=>r.symbol===symbol)&&<p>Sem registros deste par.</p>}</div><small>{history.pending_count} pendentes · {history.settlement_event_count} eventos{history.truncated?' · amostra limitada':''}<br/>{historyFonte==='relay'?'Fila Supabase do motor · heartbeat 15s':'Restaurado do SQLite · não ao vivo'}</small>{historyFonte==='local'&&<small className="v7-pnl">{(()=>{const hoje=new Date();hoje.setHours(0,0,0,0);const ms=hoje.getTime();const ops=history.operations.filter((r:any)=>typeof r.profit==='number'&&typeof r.decided_at==='number'&&r.decided_at*1000>=ms);const soma=ops.reduce((a:number,r:any)=>a+r.profit,0);return `Resultado hipotético do dia: ${soma>=0?'+':''}${soma.toFixed(2)} USD · parada automática não exposta nesta API`;})()}</small>}{historyFonte==='relay'&&<small className="v7-pnl">Lucro real da corretora quando publicado pelo motor; ausente = indisponível, nunca estimado.</small>}</>:<><div className="v7-history-empty"><span>◷</span><b>Histórico indisponível</b><p>Fonte local não configurada ou sem conexão. Nenhum resultado é inventado.</p></div><small>Configure a pasta dedicada do host.<br/>Não usa votos para inferir WIN/LOSS.</small></>}</aside>
      <div className="v7-pets v7-pets-row">{agents.map((agent)=>{return <article key={agent.id} className={'v7-pet'+(agent.id==='multiround_debate'||agent.id==='risk_debate'?'':' v7-pet-minor')}><div className={'v7-bubble '+(agent.status==='observed'&&observed?'available':'')}>{agent.role==='gate'?'Gate':agent.role==='confidence_modifier'?'Ajuste':agent.role==='filter'?(observed&&agent.status==='observed'?'Filtro':'Filtro · aguardando'):observed&&agent.status==='observed'?`${agent.direction} · ${percent(agent.confidence)}`:'Indisponível'}</div>{art[agent.name]?<img src={`/v7/cats/${art[agent.name]}.png`} alt={`Gato ${agent.name}`}/>:<div className="v7-cat-placeholder" role="img" aria-label={`Arte de ${agent.name} em aprovação`}>♧<small>ARTE PENDENTE</small></div>}<b>{agent.name}</b><small>{ROTULO[agent.name]}</small>{observed&&agent.reason_code?<small className="v7-motivo">{agent.reason_code}</small>:null}{agent.peso!=null?<small className="v7-motivo">peso {agent.peso}</small>:null}</article>})}</div>
      <div className="v7-lat-dir">{ehRelay&&data?.desempenho?(()=>{const d:any=data.desempenho;const pct=(x:unknown)=>typeof x==='number'?`${(100*x).toFixed(1)}%`:'-';const be=d.curva?.breakeven;const pts:number[]=Array.isArray(d.curva?.pontos)?d.curva.pontos:[];const pr=d.placar_real||{};return <article className="v7-desempenho v7-glass"><h2>▲ DESEMPENHO</h2><p><small>Por conta (DEMO e REAL separados; legado fora do critério): </small>{Object.entries(d.por_conta||{}).map(([c,v]:[string,any])=><span className="v7-motivo" key={c}>{c} · N={v?.n??0} · acerto {pct(v?.acerto)} </span>)}</p><p><small>Curva de aprendizado (janela de {d.curva?.janela} ops; break-even {pct(be)}): </small>{pts.length>0?<svg width="240" height="48" role="img" aria-label="curva de aprendizado"><polyline fill="none" stroke="currentColor" strokeWidth="1.5" points={pts.map((v,i)=>`${(i*240/Math.max(pts.length-1,1)).toFixed(1)},${(48-48*Math.min(Math.max(v,0),1)).toFixed(1)}`).join(' ')}/>{typeof be==='number'?<line x1="0" x2="240" y1={48-48*be} y2={48-48*be} stroke="currentColor" strokeDasharray="3 3"/>:null}</svg>:<span className="v7-motivo">ainda sem {d.curva?.janela} operações liquidadas</span>}</p><p><small>Calibração (confiança prevista x acerto real): </small>{(d.calibracao||[]).map((b:any,i:number)=><span className="v7-motivo" key={i}>{b.faixa?.[0]?.toFixed?.(1)}-{b.faixa?.[1]?.toFixed?.(1)} · N={b.n} · prevista {pct(b.conf_media)} · real {pct(b.acerto)} </span>)}</p><p><small>Critério do REAL: </small><span className="v7-motivo">{pr.ops??0}/{pr.meta??200} operações da versão final</span><span className="v7-motivo">lucro {pr.lucro_positivo?'sim':'não'}</span><span className="v7-motivo">{pr.pares_acima??0}/{pr.pares_total??25} pares acima do break-even</span></p>{d.alerta_queda?.alerta?<p role="alert"><strong>ATENÇÃO: acerto da janela abaixo do break-even por 3 dias seguidos.</strong> <small>Só aviso, nada é bloqueado.</small></p>:null}</article>})():null}{ehRelay&&data?.acerto_direcional?(()=>{const a:any=data.acerto_direcional;const t:any=a.total||{};const pct=(x:unknown)=>typeof x==='number'?`${(100*x).toFixed(1)}%`:'-';const ic=Array.isArray(t.wilson95)?t.wilson95:null;return <article className="v7-acerto v7-glass"><h2>◎ ACERTO DIRECIONAL (sinais do painel)</h2><p><small>Sinais avaliados: </small>{t.sinais??0}<small> · com vela: </small>{t.n??0}<small> · acertos: </small>{t.acertos??0}<small> · taxa: </small>{pct(t.taxa)}{ic&&typeof ic[0]==='number'&&typeof ic[1]==='number'?<small> · IC95 {pct(ic[0])}-{pct(ic[1])}</small>:null}{typeof t.sem_candle==='number'&&t.sem_candle>0?<small> · sem vela: {t.sem_candle}</small>:null}</p><small>{a.aviso}</small></article>})():null}{ehRelay&&data?.aprendizado?<article className="v7-aprendizado v7-glass"><h2>✦ O QUE APRENDEU</h2>{data.aprendizado.features?<p><small>Pesos por indicador (Kairo): </small>{Object.entries(data.aprendizado.features).map(([k,v]:[string,unknown])=><span className="v7-motivo" key={k}>{k} {Number(v).toFixed(2)} </span>)}</p>:null}{data.aprendizado.priors_base?<p><small>Base histórica M15 · hora atual: </small>{Object.entries(data.aprendizado.priors_base).map(([par,m]:[string,unknown])=><span className="v7-motivo" key={par}>{String(par).replace('frx','')} · {Object.entries(m as Record<string,number>).map(([k,v])=>`${k} ${(100*Number(v)).toFixed(0)}%`).join(', ')} </span>)}</p>:null}{data.aprendizado.vol_fatores?<p><small>Calibração de volatilidade (reduz o score do par no ranking): </small>{Object.entries(data.aprendizado.vol_fatores).map(([par,v]:[string,unknown])=><span className="v7-motivo" key={par}>{String(par).replace('frx','')} ×{Number(v).toFixed(2)} </span>)}</p>:null}{data.aprendizado.anti_overfit?<p><small>Anti-overfit (encolhe o peso para 1.0 quando o recente diverge do histórico): </small>{(data.aprendizado.anti_overfit.encolhidos||[]).length===0?<span className="v7-motivo">não agiu em nenhum peso</span>:(data.aprendizado.anti_overfit.encolhidos||[]).map((e)=><span className="v7-motivo" key={e.feature}>{String(e.feature)} {Number(e.w_antes).toFixed(2)}→{Number(e.w_depois).toFixed(2)} (z {Number(e.z).toFixed(1)}) </span>)}</p>:null}<small>Taxa histórica não é garantia. Pesos começam neutros e só mudam com operações reais.</small></article>:null}</div><div className="v7-lat-esq">{ehRelay?(()=>{const b:any=data?.backtest;const pct=(x:unknown)=>typeof x==='number'?`${(100*x).toFixed(1)}%`:'-';const rodando=b?.estado==='rodando';const r:any=b?.estado==='ok'?b.resultado:null;const linhas=(o:any)=>Object.entries(o||{}).map(([k,v]:[string,any])=><tr key={k}><td>{String(k).replace('frx','')}</td><td>{v?.n??0}</td><td>{pct(v?.acerto)}</td><td>{pct(v?.breakeven)}</td><td>{typeof v?.pnl==='number'?v.pnl.toFixed(2):'-'}</td><td>{v?.acima===null||v?.acima===undefined?'-':v.acima?'acima':'abaixo'}</td></tr>);const tab=(titulo:string,o:any)=><table className="v7-bt-tabela"><caption>{titulo}</caption><thead><tr><th>chave</th><th>N</th><th>acerto</th><th>break-even</th><th>P&amp;L (US$)</th><th></th></tr></thead><tbody>{linhas(o)}</tbody></table>;return <article className="v7-backtest v7-glass"><h2>⟲ BACKTEST (M15, somente leitura)</h2><p><label><input type="checkbox" checked={btGrafico} onChange={(e)=>setBtGrafico(e.target.checked)} disabled={btBusy||rodando}/> Incluir estudo de gráfico (mais lento)</label> <button type="button" onClick={rodarBacktest} disabled={btBusy||rodando}>Rodar backtest</button> {btMsg?<small>{btMsg}</small>:null}</p>{rodando?<p role="status"><small>{b.fase==='coleta'?'Baixando velas M15 (leitura pública)…':`Simulando ${b.feito??0}/${b.total??25}${b.par?` · ${String(b.par).replace('frx','')}`:''}`}</small><progress max={b.total??25} value={b.feito??0}/></p>:null}{b?.estado==='erro'?<p role="alert"><small>O backtest falhou ({String(b.erro||'erro')}). Tente de novo.</small></p>:null}{r?<div><p><strong>Total:</strong> N={r.total?.n} · acerto {pct(r.total?.acerto)} · break-even {pct(r.total?.breakeven)} · P&amp;L US$ {typeof r.total?.pnl==='number'?r.total.pnl.toFixed(2):'-'}</p>{tab('Por par',r.par)}{tab('Por hora (BRT)',r.hora)}{tab('Por direção',r.direcao)}{Array.isArray(r.payout_padrao)&&r.payout_padrao.length>0?<p role="alert"><small>AVISO: payout {String(r.payout_padrao_valor)} usado só como último recurso em {r.payout_padrao.map((s:string)=>s.replace('frx','')).join(', ')} (sem payout do seletor nem registrado).</small></p>:null}{Array.isArray(r.coleta_falhou)&&r.coleta_falhou.length>0?<p><small>Sem velas: {r.coleta_falhou.map((s:string)=>s.replace('frx','')).join(', ')}.</small></p>:null}<small>{r.aviso} Gráfico: {r.grafico?'ligado':'desligado'}. Nunca entra no aprendizado.</small></div>:null}</article>})():null}</div>
      {/* v7-indices and v7-medo grid cards are rendered by MarketCards. */}
      <MarketCards/>
      <article className="v7-noticias v7-glass"><h2>◉ NOTÍCIAS · FUMI + CALENDÁRIO</h2><strong className={fumiObs?'positive':'warning'}>{fumiObs?`Fumi: ${fumi.direction||'sem direção'} · ${percent(fumi.confidence)}`:'aguardando dados'}</strong><p>Calendário (Tokei): {tokeiObs?(data?.tokei.block_new_entries?'BLOQUEADO':'LIVRE NA OBSERVAÇÃO'):'aguardando leitura'}{tokeiObs?` · ${reasons[data?.tokei.reason_code||'']||'Sem leitura de calendário/mercado'}`:''}{tokeiVolta?` · ${tokeiVolta}`:''}</p><small>Notícias de alto impacto travam entradas 15 min antes e 30 min depois.<br/>Os títulos entram na decisão do agente.</small></article>
      <div className="v7-erros v7-glass" role="status"><b>⚠ ERROS DO MOTOR</b>{erros===null?<span className="warn">fonte de erros indisponivel neste painel</span>:erros.length===0?(errosModo==='service'?<span className="ok">sem erros recentes do motor</span>:<span className="warn">nenhum erro visivel para esta conta; nao confirma que o motor esta sem erros</span>):<span title={String(erros[0].corpo||'')}>{erros.length} recente{erros.length>1?'s':''} · ultimo {typeof erros[0].ts_epoch==='number'?`ha ${Math.max(0,Math.floor((nowMs/1000-erros[0].ts_epoch)/60))} min`:'sem hora'}{erros[0].papel?` \u00b7 ${erros[0].papel}`:''}{erros[0].modelo?` \u00b7 ${erros[0].modelo}`:''} · {String(erros[0].corpo||'').slice(0,90)}</span>}</div><ErrosAba/>
      <footer className="v7-footer"><span>{ehRelay?'Fonte: motor do dono · tempo real':'Fonte: diário local'} · Dados antigos não são exibidos como atuais.</span><span>11 agentes · 8 votam (Tokei gate · Atlas ajuste) · entrada forçada em DEMO · Tokei trava entradas</span><span>DEMO · {VERSAO.curto}</span></footer>
    </div>
    {confirmStop&&<div className="v7-dialog-back" role="presentation" onClick={()=>!stopBusy&&setConfirmStop(false)}><div className="v7-dialog v7-glass" role="alertdialog" aria-modal="true" aria-label="Confirmar parada de tudo" onClick={e=>e.stopPropagation()}><h2>■ PARAR TUDO</h2><p>{ehRelay?'Enfileirar comando STOP assinado (HMAC) no relay. O motor Windows cria STOP_DONO persistente no próximo polling e para de abrir operações DEMO.':'Criar STOP_DONO no app local. O launcher interrompe o contínuo DEMO no próximo ciclo (<=5s) e não abre novas operações.'}</p><p>Contrato eventualmente aberto liquida até o fim (settlement não é cancelado).</p><div className="v7-dialog-actions"><button type="button" className="v7-parar" disabled={stopBusy} onClick={()=>pararTudo(ehRelay)}>{stopBusy?'Enviando…':'Confirmar parada'}</button><button type="button" disabled={stopBusy} onClick={()=>setConfirmStop(false)}>Cancelar</button></div></div></div>}
    {stopMsg&&<div className={'v7-stopmsg v7-glass'+(stopRealErro?' v7-stopmsg-erro':'')} role={stopRealErro?'alert':'status'}>{stopMsg}<button type="button" onClick={()=>setStopMsg(null)}>✕</button></div>}
    </div>
  </section>;
}
