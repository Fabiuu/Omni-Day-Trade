'use client';
import { useEffect, useState } from 'react';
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
// ui/painel-novo (item 4, reskin): tela principal identica a
// docs/design/referencia-front-novo-FINAL-20261130.jpg. Mesmos
// fetch/hooks/handlers/endpoints; so HTML/CSS/layout mudam. Tudo que
// nao esta na imagem foi para a engrenagem (/config).
import { adaptRelayStatus, adaptRelayTrades, adaptRelayCandles, placarBreakeven } from '../lib/relay-painel';
import VERSAO from '../lib/versao';
import { FOREX_PARES, rotuloPar } from '../lib/forex-pares';

type Agent = { id:string; name:string; role:string; status:string; direction:string|null; confidence:number|null; reason_code?:string|null; peso?:number|null };
type Status = { heartbeat_ts_epoch?:number; schema_version:number; symbol:string; conta:string|null; status:string; age_s:number|null; execution_allowed:boolean; source?:string; agents:Agent[];
  tokei:{status:string;block_new_entries:boolean;reason_code:string}; atlas:{status:string;adjustment:number|null;confidence:number|null;calibrated:boolean};
  contrato_aberto_informado?:boolean; estado_robo?:string|null; halt_reason?:string|null; conta_demo_autenticada?:boolean|null; contrato_aberto?:any; ultimo_buy?:any; saldo_demo?:number|null; saldo_demo_ts?:number|null;
  decisoes?:Array<{ts:number;symbol:string;acao:string;motivo:string|null}>|null;
  stake_usd?:string; stake_usd_pendente?:string|null; real_somente_leitura?:boolean; stats_dia_real?:Record<string,number>|null; contrato_aberto_real?:Record<string,unknown>|null;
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
const percent=(n:number|null|undefined)=>typeof n==='number' ? `${(n*100).toFixed(0)}%` : 'Indisponível';

// f9w (decisão registrada): intervalo por env de build, default 5000
// inalterado; subir reduz RAM/CPU do renderer (medir antes).
const FX_POLL_MS = Number(process.env.NEXT_PUBLIC_PAINEL_POLL_MS) || 5000;

// ui/painel-novo (item 4, decisão do dono):
// o botao DEMO | REAL do topo e UM clique, sem confirmacao e sem
// etapas extras. Este hook e a UNICA funcao do toggle: o clique chama
// onToggleConta('REAL'|'DEMO') e nada mais. A ligacao com as rotas
// real-site entra no PR de protecoes em REAL; ate la o hook e um STUB
// claro e marcado: NAO troca o modo, so avisa no console e devolve
// 'stub'. O botao NAO fica desabilitado.
export function onToggleConta(conta: 'REAL' | 'DEMO'): 'stub' {
  if (typeof window !== 'undefined') {
    console.warn('[STUB onToggleConta] troca DEMO|REAL ainda nao ligada — PR de protecoes em REAL:', conta);
  }
  return 'stub';
}

// ui/painel-novo: globo wireframe (SVG, sem imagem binaria — o
// conector GitHub nao empurra binario; o globo e recriado em vetor
// com a mesma posicao/tamanho/cores da referencia). Grade + contorno
// das Americas estilizado; atras dos candles, sem dado.
function GloboSvg() {
  return <svg className="v7-globo" viewBox="0 0 400 400" aria-hidden="true">
    <defs>
      <clipPath id="globoClip"><circle cx="200" cy="200" r="188" /></clipPath>
      <radialGradient id="globoGlow" cx="50%" cy="50%" r="50%">
        <stop offset="0%" stopColor="#3b82f6" stopOpacity="0.28" />
        <stop offset="100%" stopColor="#3b82f6" stopOpacity="0" />
      </radialGradient>
    </defs>
    <circle cx="200" cy="200" r="188" fill="url(#globoGlow)" />
    <g clipPath="url(#globoClip)" stroke="rgba(148,163,184,.38)" strokeWidth="1" fill="none">
      <line x1="200" y1="12" x2="200" y2="388" />
      <line x1="12" y1="200" x2="388" y2="200" />
      <line x1="12" y1="120" x2="388" y2="120" />
      <line x1="12" y1="280" x2="388" y2="280" />
      <ellipse cx="200" cy="200" rx="62" ry="188" />
      <ellipse cx="200" cy="200" rx="124" ry="188" />
      <ellipse cx="200" cy="200" rx="172" ry="188" />
    </g>
    <path d="M 82 132 C 110 96, 168 82, 214 88 C 258 93, 292 108, 298 132 C 302 152, 282 168, 262 176 C 244 182, 228 186, 214 198 C 202 208, 194 222, 200 236 C 206 250, 222 248, 230 258 C 236 268, 224 282, 216 296 C 208 312, 206 336, 214 356 C 220 372, 232 380, 240 368 C 250 352, 262 330, 282 308 C 298 290, 306 272, 300 254 C 294 238, 272 232, 258 224 C 244 216, 232 208, 224 196 C 216 184, 214 168, 226 156 C 240 142, 262 138, 276 146 C 288 152, 296 146, 292 134 C 288 122, 268 118, 246 116 C 210 112, 160 118, 132 128 C 108 136, 88 140, 82 132 Z"
      fill="none" stroke="rgba(165,180,252,.75)" strokeWidth="1.2" strokeLinejoin="round" />
    <circle cx="200" cy="200" r="188" fill="none" stroke="rgba(148,163,184,.5)" strokeWidth="1.5" />
  </svg>;
}

// ui/painel-novo: linha de backup do rodape. Le /api/backup/status
// (PC local); sem a rota (Vercel) ou com erro, nao renderiza nada.
function BackupLinha() {
  const [estado, setEstado] = useState<{ estado?: string; alerta?: boolean; ultimo_ok_ts?: number | null; drive?: string } | null>(null);
  useEffect(() => {
    let vivo = true;
    const ler = async () => {
      try {
        const r = await fetch('/api/backup/status', { cache: 'no-store' });
        const j = r.ok ? await r.json() : null;
        if (vivo) setEstado(j);
      } catch { if (vivo) setEstado(null); }
    };
    ler();
    const id = setInterval(ler, 5 * 60 * 1000);
    return () => { vivo = false; clearInterval(id); };
  }, []);
  if (!estado || typeof estado.estado !== 'string') return null;
  const haQuanto = (ts: number | null | undefined) => {
    if (typeof ts !== 'number') return '';
    const h = Math.max(0, Math.floor((Date.now() / 1000 - ts) / 3600));
    return h < 1 ? 'menos de 1h' : h + 'h';
  };
  const texto = estado.estado === 'atrasado'
    ? 'Backup atrasado: mais de 36 h sem backup'
    : estado.estado === 'falhou'
      ? 'Último backup falhou'
      : estado.estado === 'ok'
        ? 'Backup ok há ' + haQuanto(estado.ultimo_ok_ts)
        : 'Backup: aguardando o primeiro';
  const drive = estado.drive === 'conectado' ? ' · Drive conectado' : ' · Drive não conectado';
  return <span className={estado.alerta === true ? 'v7-footer-alerta' : undefined}>{texto + drive}</span>;
}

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
    {/* STUB (item 4, §6 nº 5): a linha tracejada e o ULTIMO FECHAMENTO,
        como hoje. A linha de PRECO DE ENTRADA ("entrada 2.30114" da
        referencia) precisa de um campo verificado em contrato_aberto
        (hoje so existem direction/stake/payout/contract_id/vencimento);
        sem campo, nao se inventa a linha. Listado no PR. */}
    <line x1={padL} x2={W - padR} y1={y(last)} y2={y(last)} stroke="#d1b9f4" strokeWidth="1" strokeDasharray="5,4" />
    <text x={W - padR + 4} y={y(last) - 4} fontSize="8" fill="#e9e9fa" fontWeight="700">{last.toFixed(5)}</text>
  </svg>;
}

export default function ForexStatusPanel() {
  const [symbol,setSymbol]=useState('frxEURUSD');
  // ui/painel-novo (§6 nº 3): o seletor de 25 pares mora na
  // engrenagem (/config) e grava 'odt_par_exibicao' no localStorage;
  // o painel le na montagem e segue exibindo status.symbol.
  useEffect(()=>{
    try{
      const salvo=window.localStorage.getItem('odt_par_exibicao');
      if(salvo&&FOREX_PARES.includes(salvo as any)) setSymbol(salvo);
    }catch{}
  },[]);
  const [history,setHistory]=useState<any>(null);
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
        if(!disposed){setHistory(value);setPlacarTotalRows(value.operations as Array<Record<string,unknown>>);}
      }catch{
        // v22x22: sem API local (Vercel), o historico vem do relay
        // (odt_trades: resultado REAL da corretora em DEMO).
        try{const rr=await fetch('/api/forex/relay/trades?limit=50',{cache:'no-store',signal:controller.signal});
          if(!rr.ok)throw new Error('unavailable');const rows=await rr.json();
          const value=adaptRelayTrades(rows,symbol);
          if(!value)throw new Error('invalid');
          if(!disposed){setHistory(value);setPlacarTotalRows(rows as Array<Record<string,unknown>>);}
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
  useEffect(()=>{
    let disposed=false;
    async function refreshErros(){
      try{
        const r=await fetch('/api/forex/relay/erros?limit=5',{cache:'no-store'});
        if(!r.ok)throw new Error('unavailable');
        const rows=await r.json();
        if(!Array.isArray(rows))throw new Error('invalid');
        if(!disposed){setErros(rows);}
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

  // ui/painel-novo: colunas FIXAS por agente, como na referencia.
  // Esquerda "A FAVOR · CALL": Hikari, Kairo, Fogueira, Fumi, Hibana,
  // Mamoru. Direita "CONTRA E FILTROS": Raiden, Tokei, Azathoth,
  // Atlas, Yami + cartao Consenso/Quorum. A bolha mostra a direcao
  // ao vivo do voto (CALL/PUT · confianca).
  const COL_ESQ=['favor','analyst_technical','synthesis','analyst_news','multiround_debate','risk_debate'];
  const COL_DIR=['analyst_volatility','entry_timer','timemachine','analyst_context_score','contra'];
  const ROTULO_CURTO: Record<string,string> = {Hikari:'Favor',Kairo:'Análise técnica',Fogueira:'Síntese',Fumi:'Notícias',Hibana:'Debate',Mamoru:'Defesa',Raiden:'Volatilidade',Tokei:'Timing',Azathoth:'Monte Carlo',Atlas:'Contexto',Yami:'Contra'};
  const GLIFO: Record<string,string> = {Hikari:'✦',Kairo:'◆',Fogueira:'▲',Fumi:'●',Hibana:'✧',Mamoru:'■',Raiden:'ϟ',Tokei:'◷',Azathoth:'◎',Atlas:'❖',Yami:'☾'};
  const agents=(data?.agents||unavailable);
  const porId: Record<string,Agent> = {};
  agents.forEach(a=>{porId[a.id]=a;});
  const observed=data?.status==='observed';
  const voters=agents.filter(a=>a.role==='vote');
  const call=voters.filter(a=>observed&&a.status==='observed'&&a.direction==='CALL').length;
  const put=voters.filter(a=>observed&&a.status==='observed'&&a.direction==='PUT').length;
  // v22x36f (fila Driver item 3): 8 votantes de direcao (Raiden fora,
  // e filtro); indisponiveis = votantes sem CALL/PUT observado.
  // Quorum (§6 nº 1, decisão do dono): dado REAL, nunca enfeite —
  // mostra observados/votantes reais (hoje /8), no mesmo cartao.
  const quorumTxt=`${call+put}/8`;
  // v22x23 (decisão registrada): no caminho relay os rotulos vem SO do
  // heartbeat (estado_robo/conta_demo_autenticada/contrato_aberto);
  // campo ausente = 'sem dado do relay', NUNCA bloqueado/pausado.
  const ehRelay=data?.source==='relay';
  const estadoRobo=ehRelay?(data?.estado_robo??null):null;
  const haltInfo=haltView(observed?estadoRobo:null,data?.halt_reason);
  const pauseFromCommand=!!lastPause&&lastPause.kind==='pause'&&(lastPause.ts>(data?.heartbeat_ts_epoch??0)||!['operando','pausado','halt'].includes(data?.estado_robo??''));
  const offerResume=!haltInfo&&((observed&&data?.estado_robo==='pausado')||pauseFromCommand);
  // decisão registrada: sem dado ou heartbeat velho = SEM CONEXAO, nunca estado velho.
  const rotRobo=rotuloRobo({temDado:data!==null,ehRelay,vivo:observed,estado:estadoRobo,execucaoPermitida:data?.execution_allowed,ultimoSinalEpoch:ehRelay&&typeof (data as any)?.heartbeat_ts_epoch==='number'?(data as any).heartbeat_ts_epoch:ultimoSinal});
  // Conta em uso: DEMO, salvo REAL somente leitura (liquidando
  // contrato REAL aberto). O toggle chama onToggleConta (STUB).
  const contaAtual=data?.real_somente_leitura?'REAL':(data?.conta??'DEMO');
  const parExibicao=data?.symbol??symbol;

  // v22x28: stats da faixa (maquete v7). Fonte unica de resultado/
  // trades = stats_dia (state.json local ou heartbeat relay); saldo,
  // limite diario e parada automatica NAO tem fonte real = "sem dado".
  const stats=candlesView?.stats_dia??null;
  // v22x29 (decisão registrada): Saldo Atual = saldo DEMO real. Relay:
  // coluna saldo_demo do heartbeat (saldo.json ou balance_after do
  // recibo). Local: saldo_demo do state.json do launcher. Ausente ou
  // stale = 'sem dado'.
  const saldo=(ehRelay?(observed&&typeof data?.saldo_demo==='number'?data.saldo_demo:null):(candlesView?.status==='observed'&&typeof candlesView?.saldo_demo==='number'?candlesView.saldo_demo:null));
  const saldoTs=(ehRelay?(typeof data?.saldo_demo_ts==='number'?data?.saldo_demo_ts:null):(typeof candlesView?.saldo_demo_ts==='number'?candlesView?.saldo_demo_ts:null));
  const saldoAntigo=saldo!==null&&saldoTs!==null&&(Date.now()/1000-saldoTs)>600;
  const saldoHora=saldoTs!==null?new Date(saldoTs*1000).toLocaleTimeString('pt-BR',{hour:'2-digit',minute:'2-digit'}):null;
  const payoutAtual=(()=>{const c=data?.contrato_aberto;const b=data?.ultimo_buy;
    const p=(c&&typeof c.payout==='number')?c.payout:(b&&typeof b.payout==='number')?b.payout:null;
    return (ehRelay&&!observed)?null:p;})();
  const money=(v:number)=>`${v<0?'-':''}$${Math.abs(v).toFixed(2)}`;
  const moneyBR=(v:number)=>money(v).replace('.',',');
  const candlesDoSimbolo=(candlesView&&candlesView.symbol===symbol&&candlesView.status==='observed')?candlesView.candles:[];
  const ultimoClose=candlesDoSimbolo.length?candlesDoSimbolo[candlesDoSimbolo.length-1][4]:null;
  // placar breakeven (so tela, leitura do odt_trades; zero motor): por par E total
  const placarPar=placarBreakeven(((history?.operations||[]) as Array<Record<string,unknown>>).filter((r)=>r.symbol===symbol));
  const placarTotal=placarBreakeven(placarTotalRows);
  const feedAtrasoTxt=(()=>{if(!candlesDoSimbolo.length)return null;const fim=candlesDoSimbolo[candlesDoSimbolo.length-1][0]+900;const s=Math.max(0,Math.floor(nowMs/1000-fim));return s<90?`há ${s}s`:`há ${Math.floor(s/60)} min`;})();
  // Consenso: confianca consolidada (Atlas) + direcao da maioria.
  const consensoConf=observed&&typeof data?.atlas.confidence==='number'?data.atlas.confidence:null;
  const consensoDir=call>put?'CALL':put>call?'PUT':null;
  const consensoTxt=consensoConf!==null&&consensoDir?`${consensoConf.toFixed(2).replace('.',',')} ${consensoDir}`:'aguardando';
  // Contrato aberto (chip do grafico): direcao + stake. Hora de
  // entrada: STUB (§6 nº 5) — contrato_aberto nao publica hora (nem
  // preco) de entrada verificados; o chip mostra so direcao + stake.
  const contratoAberto=ehRelay?data?.contrato_aberto:null;
  const chipDir=typeof contratoAberto?.direction==='string'?contratoAberto.direction:null;
  const chipStake=typeof contratoAberto?.stake==='number'?contratoAberto.stake:null;
  const pctBR=(x:number)=>`${(100*x).toFixed(1).replace('.',',')}%`;
  const totalTrades=(stats&&typeof stats.wins_total==='number'&&typeof stats.losses_total==='number')?stats.wins_total+stats.losses_total:null;
  const acertoTotal=totalTrades!==null&&totalTrades>0&&typeof stats?.wins_total==='number'?stats.wins_total/totalTrades:null;
  const errosTxt=erros===null?'fonte de erros indisponível':erros.length===0?'sem erros recentes do motor':`${erros.length} erro${erros.length>1?'s':''} recente${erros.length>1?'s':''} · último há ${typeof erros[0].ts_epoch==='number'?Math.max(0,Math.floor((nowMs/1000-erros[0].ts_epoch)/60))+' min':'sem hora'}`;
  const relayTxt=ehRelay?(observed?'relay vivo':'relay sem dados'):connection;
  const pillTxt=rotRobo.semConexao?rotRobo.texto:(offerResume?'Robô pausado · Forex 15 min':observed?'Robô operando · Forex 15 min':'Robô · Forex 15 min');
  const pillDot=rotRobo.semConexao?'v7-pill-dot ambar':offerResume?'v7-pill-dot ambar':'v7-pill-dot';

  function bolha(a:Agent){
    const obs=observed&&a.status==='observed';
    if(a.role==='gate')return <span className="v7-agente-bolha">Gate</span>;
    if(a.role==='confidence_modifier')return <span className="v7-agente-bolha">Ajuste</span>;
    if(a.role==='filter')return <span className="v7-agente-bolha">{obs?'Filtro':'Filtro · aguardando'}</span>;
    if(obs&&a.direction)return <span className={'v7-agente-bolha '+(a.direction==='CALL'?'call':'put')}>{a.direction} · {percent(a.confidence)}</span>;
    return <span className="v7-agente-bolha">Indisponível</span>;
  }
  function cartaoAgente(id:string,lado:'esq'|'dir'){
    const a=porId[id];
    if(!a)return null;
    const ico=<span className="v7-agente-ico" aria-hidden="true">{GLIFO[a.name]||'○'}</span>;
    const txt=<span className="v7-agente-txt"><b>{a.name}</b><small>{ROTULO_CURTO[a.name]||a.role}</small></span>;
    return <article key={a.id} className={'v7-agente v7-glass'+(lado==='dir'?' dir':'')}>
      {lado==='esq'?<>{ico}{txt}{bolha(a)}</>:<>{bolha(a)}{txt}{ico}</>}
    </article>;
  }

  return <section className="v7" aria-label="Omni Day Trade, painel Forex">
    <div className="v7-stage"><div className="v7-art" aria-hidden="true"/>
    <svg className="v7-deco-malha" viewBox="0 0 220 130" aria-hidden="true">
      <g stroke="rgba(148,163,184,.22)" strokeWidth="1" fill="none">
        <path d="M10 120 L60 70 L110 95 L170 40 L210 60 M60 70 L95 30 L140 60 M110 95 L150 120 M95 30 L140 60 L170 40" />
        <circle cx="10" cy="120" r="3" fill="rgba(148,163,184,.3)" stroke="none" />
        <circle cx="60" cy="70" r="3" fill="rgba(148,163,184,.3)" stroke="none" />
        <circle cx="110" cy="95" r="3" fill="rgba(148,163,184,.3)" stroke="none" />
        <circle cx="170" cy="40" r="3" fill="rgba(148,163,184,.3)" stroke="none" />
        <circle cx="210" cy="60" r="3" fill="rgba(148,163,184,.3)" stroke="none" />
        <circle cx="95" cy="30" r="3" fill="rgba(148,163,184,.3)" stroke="none" />
        <circle cx="140" cy="60" r="3" fill="rgba(148,163,184,.3)" stroke="none" />
      </g>
    </svg>
    <svg className="v7-deco-tend" viewBox="0 0 200 110" aria-hidden="true">
      <g fill="none" strokeWidth="1.4">
        <polyline points="0,90 30,70 60,78 90,50 120,58 150,30 180,38 200,18" stroke="rgba(67,209,124,.5)" />
        <polyline points="0,100 40,88 80,92 120,76 160,84 200,66" stroke="rgba(255,93,126,.45)" />
      </g>
      <text x="6" y="14" fontSize="8" fill="rgba(167,170,197,.7)" letterSpacing="2">TENDÊNCIAS</text>
    </svg>
    <div className="v7-screen">
      <header className="v7-top">
        <div className="v7-brand"><img className="v7-brand-icon" src="/apple-touch-icon.png" alt=""/><div><b>Omni Day Trade</b><small>Trade · Analyze · Evolve</small></div></div>
        <div className="v7-pill" role="status"><span className={pillDot} aria-hidden="true"/> {pillTxt}</div>
        <div className="v7-modes">
          <div className="v7-toggle-conta" role="group" aria-label="Conta">
            <button type="button" className={contaAtual==='DEMO'?'on':''} onClick={()=>onToggleConta('DEMO')} title="Conta DEMO — um clique; a troca para REAL entra no PR de proteções em REAL.">DEMO</button>
            <button type="button" className={contaAtual==='REAL'?'on':''} onClick={()=>onToggleConta('REAL')} title="Conta REAL — um clique; a troca para REAL entra no PR de proteções em REAL.">REAL</button>
          </div>
          {!haltInfo&&<button type="button" className="v7-pausa" disabled={pauseBusy} onClick={()=>pausarRetomar(ehRelay,offerResume)} title="Pausa normal: para de abrir operações novas sem acionar a emergência (STOP_DONO). Reversível com RETOMAR.">{pauseBusy?'Enviando…':offerResume?'▶ RETOMAR':'❚❚ PAUSAR'}</button>}
          <button type="button" className="v7-parar" onClick={()=>{setStopMsg(null);setConfirmStop(true);}} title="PARAR TUDO: decisão registrada. Local cria STOP_DONO; na Vercel enfileira comando HMAC stop no relay. Sempre com confirmação.">■ PARAR</button>
          <a className="v7-gear" href="/config" title="Configurações: conexões, chaves de IA, painel remoto e alertas. Reabre a Configuração Inicial a qualquer momento.">⚙</a>
        </div>
      </header>

      <aside className="v7-agentes esq" aria-label="A favor, CALL">
        <h2 className="v7-agentes-head">A FAVOR · CALL</h2>
        {COL_ESQ.map(id=>cartaoAgente(id,'esq'))}
      </aside>
      <aside className="v7-agentes dir" aria-label="Contra e filtros">
        <h2 className="v7-agentes-head">CONTRA E FILTROS</h2>
        {COL_DIR.map(id=>cartaoAgente(id,'dir'))}
        <article className="v7-agente v7-glass dir" key="quorum">
          <span className="v7-agente-bolha">{quorumTxt}</span>
          <span className="v7-agente-txt"><b>Consenso</b><small>Quorum</small></span>
          <span className="v7-agente-ico" aria-hidden="true">◐</span>
        </article>
      </aside>

      <div className="v7-centro-head v7-glass">
        <div className="v7-ch-bloco"><small>SALDO DEMO</small><b className={saldoAntigo?'v7-saldo-antigo':undefined}>{saldo!==null?`$${saldo.toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2})}`:'sem dado'}</b></div>
        <div className="v7-ch-consenso"><small>CONSENSO</small><b>{consensoTxt}</b>
          {consensoConf!==null&&consensoDir?<div className="v7-consenso-barra" role="img" aria-label={`Consenso ${consensoTxt}`}><span className={consensoDir==='CALL'?'teal':'red'} style={{width:`${Math.round(consensoConf*100)}%`}}/><span className={consensoDir==='CALL'?'red':'teal'} style={{width:`${Math.round((1-consensoConf)*100)}%`}}/></div>:<div className="v7-consenso-barra vazia"><span style={{width:'100%'}}/></div>}
        </div>
        <div className="v7-ch-sessoes"><small>NY&nbsp;&nbsp;LDN&nbsp;&nbsp;TKY</small></div>
        <div className="v7-ch-bloco direita"><small>HOJE</small><b className={stats&&stats.resultado_dia!==null&&stats.resultado_dia<0?'v7-neg':undefined}>{stats&&stats.resultado_dia!==null?moneyBR(stats.resultado_dia):'sem dado'}</b></div>
      </div>

      <article className="v7-chart v7-glass">
        <div className="v7-chart-head">
          <b className="v7-par">{rotuloPar(parExibicao)}</b>
          <span className="v7-m15">M15</span>
          {chipDir&&<span className={'v7-chip '+(chipDir==='CALL'?'call':'put')}>{chipDir}{chipStake!==null?` · $${chipStake}`:''}</span>}
          <span className="v7-source" role="status">{ultimoClose!==null?ultimoClose.toFixed(5):''}</span>
        </div>
        <div className="v7-plot">
          <GloboSvg/>
          {haltInfo?<div className="v7-halt-minimal" role="alert"><b>HALT: {haltInfo.cause}</b><span>Próximo passo: {haltInfo.next}</span></div>
          :data?.real_somente_leitura?<div className="v7-halt-minimal" role="status"><b>CONTA REAL · SOMENTE LEITURA</b><span>Liquidando contrato REAL aberto. Nenhuma compra nova na conta REAL sem clique. Volta sozinho para DEMO.</span></div>
          :offerResume?<div className="v7-halt-minimal" role="alert"><b>MOTOR PAUSADO</b><span>Retome no botão RETOMAR. Nenhuma operação nova é aberta.</span></div>:null}
          {candlesDoSimbolo.length?<CandleChart candles={candlesDoSimbolo}/>:<div className="v7-empty"><span>◈</span><b>Gráfico em preparação</b><p>{candlesView?.status==='stale'?'Aguardando novos candles.':'Aguardando os primeiros candles do motor.'}</p><small>Aguardando os candles reais do motor. Assim que o primeiro registro chegar, o gráfico aparece aqui.</small></div>}
        </div>
      </article>

      <div className="v7-stats v7-glass">
        <div><small>SALDO ATUAL</small><b className={saldoAntigo?'v7-saldo-antigo':undefined}>{saldo!==null?`$${saldo.toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2})}`:'sem dado'}</b>{saldo!==null&&saldoHora!==null&&<small className="v7-saldo-hora">{saldoAntigo?'antigo · ':''}atualizado às {saldoHora}</small>}</div>
        <div><small>PAYOUT ATUAL</small><b>{payoutAtual!==null?payoutAtual.toFixed(2).replace('.',','):'sem dado'}</b></div>
        <div><small>RESULTADO DIA</small><b className={stats&&stats.resultado_dia!==null&&stats.resultado_dia<0?'v7-neg':undefined}>{stats&&stats.resultado_dia!==null?moneyBR(stats.resultado_dia):'sem dado'}</b></div>
        <div><small>TRADES DIA</small><b>{stats&&stats.trades_dia!==null?String(stats.trades_dia):'sem dado'}</b></div>
        <div><small>PLACAR DIA</small><b>{stats&&typeof stats.wins_dia==='number'&&typeof stats.losses_dia==='number'?`${stats.wins_dia}W · ${stats.losses_dia}L`:'sem dado'}</b></div>
        <div><small>TOTAL ACERTO</small><b>{acertoTotal!==null?pctBR(acertoTotal):'sem dado'}</b></div>
        <div title="Taxa de acerto do par vs breakeven da corretora (1/(payout/stake) médio). Taxa histórica não é garantia."><small>BREAKEVEN PAR</small><b>{placarPar.breakeven!==null?pctBR(placarPar.breakeven):'sem dado'}</b></div>
        <div title="Taxa de acerto de todos os pares vs breakeven da corretora (1/(payout/stake) médio). Taxa histórica não é garantia."><small>BREAKEVEN TOTAL</small><b>{placarTotal.breakeven!==null?pctBR(placarTotal.breakeven):'sem dado'}</b></div>
        {/* STUB (item 4; itens 30/31): limite diario e parada auto nao
            tem endpoint — o valor exibido ("sem limite"/"desligada") e o
            estado atual honesto, nao uma configuracao. Listado no PR. */}
        <div title="Sem limite de perda diaria em DEMO"><small>LIMITE DIÁRIO</small><b>sem limite</b></div>
        <div title="Parada automática desligada em DEMO"><small>PARADA AUTO</small><b>desligada</b></div>
      </div>

      <footer className="v7-footer">
        <span className="v7-footer-erros">● Erros do motor: {errosTxt} · {relayTxt}{feedAtrasoTxt?` · feed ${feedAtrasoTxt}`:''}</span>
        <svg className="v7-onda" viewBox="0 0 220 24" aria-hidden="true">
          <polyline points="0,12 10,6 20,16 30,8 40,14 50,5 60,15 70,9 80,13 90,6 100,16 110,8 120,14 130,5 140,15 150,9 160,13 170,6 180,16 190,8 200,14 210,6 220,12" fill="none" stroke="rgba(139,92,246,.55)" strokeWidth="1.2" />
        </svg>
        <span className="v7-footer-dir"><BackupLinha/><b>{VERSAO.curto} · {contaAtual}</b></span>
      </footer>
    </div>
    {confirmStop&&<div className="v7-dialog-back" role="presentation" onClick={()=>!stopBusy&&setConfirmStop(false)}><div className="v7-dialog v7-glass" role="alertdialog" aria-modal="true" aria-label="Confirmar parada de tudo" onClick={e=>e.stopPropagation()}><h2>■ PARAR TUDO</h2><p>{ehRelay?'Enfileirar comando STOP assinado (HMAC) no relay. O motor Windows cria STOP_DONO persistente no próximo polling e para de abrir operações DEMO.':'Criar STOP_DONO no app local. O launcher interrompe o contínuo DEMO no próximo ciclo (<=5s) e não abre novas operações.'}</p><p>Contrato eventualmente aberto liquida até o fim (settlement não é cancelado).</p><div className="v7-dialog-actions"><button type="button" className="v7-parar" disabled={stopBusy} onClick={()=>pararTudo(ehRelay)}>{stopBusy?'Enviando…':'Confirmar parada'}</button><button type="button" disabled={stopBusy} onClick={()=>setConfirmStop(false)}>Cancelar</button></div></div></div>}
    {stopMsg&&<div className={'v7-stopmsg v7-glass'+(stopRealErro?' v7-stopmsg-erro':'')} role={stopRealErro?'alert':'status'}>{stopMsg}<button type="button" onClick={()=>setStopMsg(null)}>✕</button></div>}
    </div>
  </section>;
}
