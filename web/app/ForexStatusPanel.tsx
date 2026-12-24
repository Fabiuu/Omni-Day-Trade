'use client';
import { useEffect, useRef, useState } from 'react';
import { haltView, haltMeasurement, haltMigravel } from '../lib/halt-painel';
import { rotuloRobo, heartbeatVivo, aplicaPoll, intervaloPoll, pillRobo, aceitaStatusLocal, preservaVotos, urlStatusContinuo } from '../lib/frescor-painel';
import { pulaRotasLocais } from '../lib/fonte-painel';
import { sessoesPainel, rotuloSessoes } from '../lib/sessoes-painel';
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
import { adaptRelayStatus, adaptRelayTrades, adaptRelayCandles, placarBreakeven, limiteDiarioEstado, redeEstado } from '../lib/relay-painel';
import { isAbstainReason, rotuloAbstain } from '../lib/abstain-painel';
import type { RecortesRelatorio } from '../lib/relay-painel';
import VERSAO from '../lib/versao';
import { FOREX_PARES, rotuloPar } from '../lib/forex-pares';
import type { ReinicioStatus } from '../lib/modo-real';
import { FaixaRealAtivo, ReinicioAviso } from './ModoRealAvisos';

type Agent = { id:string; name:string; role:string; status:string; direction:string|null; confidence:number|null; reason_code?:string|null; peso?:number|null };
type Status = { quorum_dir?:number|null; heartbeat_ts_epoch?:number; schema_version:number; symbol:string; conta:string|null; status:string; age_s:number|null; execution_allowed:boolean; source?:string; agents:Agent[];
  tokei:{status:string;block_new_entries:boolean;reason_code:string}; atlas:{status:string;adjustment:number|null;confidence:number|null;calibrated:boolean};
  contrato_aberto_informado?:boolean; estado_robo?:string|null; halt_reason?:string|null; halt_details?:unknown; conta_demo_autenticada?:boolean|null; contrato_aberto?:any; ultimo_buy?:any; saldo_demo?:number|null; saldo_demo_ts?:number|null;
  // Estado de rede do launcher (relay, chave ADITIVA); ausente = null (sem aviso).
  rede?:string|null; rede_desde?:number|null;
  decisoes?:Array<{ts:number;symbol:string;acao:string;motivo:string|null;quorum?:number|null;quorum_forcado?:boolean}>|null;
  stake_usd?:string; stake_usd_pendente?:string|null; real_somente_leitura?:boolean; stats_dia_real?:Record<string,number>|null; contrato_aberto_real?:Record<string,unknown>|null;
  // item 9: limites de perda manuais (ativo + pendente) e REAL ativo,
  // publicados pelo relay (ver adaptRelayStatus); ausente = null/false.
  limite_perda_diaria_usd?:string|null; limite_perda_diaria_usd_pendente?:string|null; limite_perda_sessao_usd?:string|null; limite_perda_sessao_usd_pendente?:string|null; real_ativo?:boolean;
  // ui/modo-real-avisos: ultimo reinicio do motor (payload local ou relay);
  // ausente/null/malformado = aviso escondido (ver lib/modo-real).
  reinicio?:ReinicioStatus|null;
  desempenho?:Record<string,any>|null;acerto_direcional?:{total?:Record<string,any>;aviso?:string;recortes?:RecortesRelatorio|null}|null;backtest?:Record<string,any>|null;aprendizado?:{features?:Record<string,number>|null;priors_base?:Record<string,Record<string,number>>|null;vol_fatores?:Record<string,number>|null;anti_overfit?:{encolhidos?:Array<{feature:string;w_antes:number;w_depois:number;z:number}>}|null}|null };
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
// ui/painel-novo (rodada 3, item 9): onda do rodape = barras verticais
// (como a forma de onda da referencia), alturas fixas e deterministicas.
const ONDA_ALTURAS = [6,10,14,8,16,12,7,15,10,18,9,13,6,11,17,8,14,10,7,16,12,9,15,8,13,17,10,6,14,11,8,16,12,9,15,7,13,10,17,8,12,6,14,9];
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

// ui/painel-novo (rodada 3, item 1): globo raster LIMPO — so o
// mapa-mundi em wireframe. A tracejada da 'entrada' (linhas 258-259)
// e os pedacos de velas (tracos brancos verticais) que estavam
// queimados no recorte da referencia foram apagados do PNG
// (web/public/globo.png -> data URI no CSS). Sem dado inventado.

// ui/painel-novo: linha de backup do rodape. Le /api/backup/status
// (PC local); sem a rota (Vercel) ou com erro, nao renderiza nada.
function BackupLinha() {
  const [estado, setEstado] = useState<{ estado?: string; alerta?: boolean; ultimo_ok_ts?: number | null; drive?: string } | null>(null);
  useEffect(() => {
    // Decisão registrada (06/12, Quest): com NEXT_PUBLIC_PAINEL_FONTE=relay
    // o painel NÃO chama /api/backup/status (404 esperado na Vercel — a
    // rota nem existe no repo); backup no relay fica pra depois do instalador.
    if (pulaRotasLocais(process.env.NEXT_PUBLIC_PAINEL_FONTE)) return;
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
  // ui/painel-novo (rodada 3, item 9): o backup mora numa pilula de
  // vidro do rodape (como na referencia); sem dado, nao renderiza nada.
  return <span className={'v7-footer-pill'+(estado.alerta === true ? ' v7-footer-alerta' : '')}>{texto + drive}</span>;
}

function CandleChart({ candles }: { candles: Candle[] }) {
  // v22x28: candles M15 REAIS (epoch, open, high, low, close), SVG
  // puro. Sem linha tracejada de ultimo fechamento (removida na
  // rodada 1 do front novo); linha de PRECO DE ENTRADA nao existe:
  // sem campo verificado em contrato_aberto, nao se inventa.
  // NENHUM preco simulado.
  // ui/painel-novo (rodada 2): viewBox 736x396 = aspecto do plot
  // (~862x464 no palco 1364x768), para as velas preencherem a altura
  // do grafico como na referencia (antes 736x182: o SVG letterbox
  // deixava as velas numa faixa fina no meio do plot). Rotulos de
  // preco do eixo Y removidos (nao existem na referencia); o ultimo
  // preco segue no cabecalho (.v7-source) e os horarios embaixo.
  const W = 736, H = 396, padL = 6, padR = 8, padT = 8, padB = 16;
  const n = candles.length;
  if (n === 0) return null;
  const hi = Math.max(...candles.map(c => c[2]));
  const lo = Math.min(...candles.map(c => c[3]));
  const range = hi - lo || 1;
  const x = (i: number) => padL + (i + 0.5) * ((W - padL - padR) / n);
  const y = (p: number) => padT + (1 - (p - lo) / range) * (H - padT - padB);
  const bw = Math.max(2, ((W - padL - padR) / n) * 0.75);
  const t = (e: number) => new Date(e * 1000).toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' });
  const ticks = [0, 0.25, 0.5, 0.75, 1].map(f => lo + f * range);
  return <svg className="v7-candles" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Candles M15 reais">
    {ticks.map((p, i) => <g key={i}>
      <line x1={padL} x2={W - padR} y1={y(p)} y2={y(p)} stroke="rgba(148,163,184,.20)" strokeWidth="1" />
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
  </svg>;
}

// ui/painel-novo (rodada 1 + 3, item 4): icone do agente como ARCO
// PARCIAL (~270°, gap no topo), nao anel fechado — so contorno, glifo
// PEQUENO dentro (fontSize 10, como na referencia), cor por
// currentColor. A cor e da COLUNA (teal na esquerda, vermelho/rosa na
// direita), nao da direcao ao vivo — igual a referencia.
function ArcoAgente({ glifo }: { glifo: string }) {
  return <svg width="100%" height="100%" viewBox="0 0 30 30" aria-hidden="true">
    <circle cx="15" cy="15" r="13.5" fill="none" stroke="currentColor" strokeWidth="1.5" strokeDasharray="63.6 21.2" transform="rotate(-45 15 15)" strokeLinecap="round" />
    <text x="15" y="15" textAnchor="middle" dominantBaseline="central" fontSize="10" fill="currentColor">{glifo}</text>
  </svg>;
}

export default function ForexStatusPanel() {
  const [symbol,setSymbol]=useState('frxEURUSD');
  // Bug 9: sem escolha salva, o par e automatico e segue a ancora do
  // backend (ultimo ciclo com votos). Forcar o padrao inicial fazia o
  // painel pedir um par sem linha e mostrar 0/5 com backend em 3/5.
  const [parAutomatico,setParAutomatico]=useState(true);
  const [parPronto,setParPronto]=useState(false);
  // ui/painel-novo (§6 nº 3): o seletor de 25 pares mora na
  // engrenagem (/config) e grava 'odt_par_exibicao' no localStorage;
  // o painel le na montagem e segue exibindo status.symbol.
  useEffect(()=>{
    try{
      const salvo=window.localStorage.getItem('odt_par_exibicao');
      if(salvo&&FOREX_PARES.includes(salvo as any)){setSymbol(salvo);setParAutomatico(false);}
    }catch{}finally{setParPronto(true);}
  },[]);
  const [history,setHistory]=useState<any>(null);
  const [placarTotalRows,setPlacarTotalRows]=useState<Array<Record<string,unknown>>>([]);
  const [nowMs,setNowMs]=useState<number>(()=>Date.now());
  // decisão registrada: ultimo heartbeat visto (hora do 'ultimo sinal').
  const [ultimoSinal,setUltimoSinal]=useState<number|null>(null);
  // diagnóstico Disk IO Supabase 06/12: sem status (painel
  // desconectado), o polling de status/erros/histórico usa o intervalo
  // longo até o status voltar; com dado, volta ao intervalo base.
  // Espelha data!==null; declarado aqui (antes dos efeitos de
  // histórico/erros) para eles dependerem dele. Só o refresh do
  // status o atualiza, junto com setData.
  const [temStatus,setTemStatus]=useState(false);
  useEffect(()=>{const t=setInterval(()=>setNowMs(Date.now()),1000);return()=>clearInterval(t);},[]);
  useEffect(()=>{
    let disposed=false;let active:AbortController|null=null;
    async function refresh(){
      active?.abort();active=new AbortController();const controller=active;const timer=setTimeout(()=>controller.abort(),4500);
      // Decisão registrada (06/12, Quest): com NEXT_PUBLIC_PAINEL_FONTE=relay
      // o painel NÃO chama /api/forex/history (503 esperado na Vercel — a
      // rota proxya o motor local) e vai direto pro relay (odt_trades).
      const historicoDoRelay=async()=>{
        const rr=await fetch('/api/forex/relay/trades?limit=50',{cache:'no-store',signal:controller.signal});
        if(!rr.ok)throw new Error('unavailable');const rows=await rr.json();
        const value=adaptRelayTrades(rows,symbol);
        if(!value)throw new Error('invalid');
        if(!disposed){setHistory(value);setPlacarTotalRows(rows as Array<Record<string,unknown>>);}
      };
      try{
        if(pulaRotasLocais(process.env.NEXT_PUBLIC_PAINEL_FONTE)){await historicoDoRelay();}
        else{try{const response=await fetch('/api/forex/history',{cache:'no-store',signal:controller.signal});
          if(!response.ok)throw new Error('unavailable');const value=await response.json();
          if(value.schema_version!==1||value.conta!=='DEMO'||value.restored!==true||value.live!==false||value.read_only!==true||!Array.isArray(value.operations)||!Array.isArray(value.pending))throw new Error('invalid');
          if(!disposed){setHistory(value);setPlacarTotalRows(value.operations as Array<Record<string,unknown>>);}
        }catch{
          // v22x22: sem API local (Vercel), o historico vem do relay
          // (odt_trades: resultado REAL da corretora em DEMO).
          await historicoDoRelay();
        }}
      }catch{if(!disposed)setHistory(null);}
      finally{clearTimeout(timer);}
    }
    const visivel=()=>{if(!document.hidden)refresh();};
    document.addEventListener('visibilitychange',visivel);
    refresh();const interval=setInterval(()=>{if(!document.hidden)refresh();},intervaloPoll(temStatus,FX_POLL_MS));
    return()=>{disposed=true;active?.abort();clearInterval(interval);document.removeEventListener('visibilitychange',visivel);};
  },[temStatus]);
  // v22x36c (assistente): erros recentes do motor no painel. Fonte:
  // /api/forex/relay/erros (odt_erros, escrito pelo relay do motor).
  // Sem a rota (export local) ou falha: aviso honesto, nada inventado.
  const [erros,setErros]=useState<any[]|null>(null);
  useEffect(()=>{
    let disposed=false;let t:ReturnType<typeof setInterval>|null=null;
    async function refreshErros(){
      try{
        const r=await fetch('/api/forex/relay/erros?limit=5',{cache:'no-store'});
        // bug 8: 404 = rota inexistente neste painel; parar o polling
        // em vez de martelar a cada ciclo (o rodape segue honesto).
        if(r.status===404){if(t)clearInterval(t);if(!disposed)setErros(null);return;}
        if(!r.ok)throw new Error('unavailable');
        const rows=await r.json();
        if(!Array.isArray(rows))throw new Error('invalid');
        if(!disposed){setErros(rows);}
      }catch{if(!disposed)setErros(null);}
    }
    refreshErros();t=setInterval(refreshErros,intervaloPoll(temStatus,FX_POLL_MS));
    return()=>{disposed=true;if(t)clearInterval(t);};
  },[temStatus]);
  const [data,setData]=useState<Status|null>(null);
  // Parcial bug 9: o efeito de polling nao depende de data (recriaria
  // o intervalo a cada poll); sem ref, a closure via o dado velho e
  // a preservacao de votos/falha usava estado atrasado.
  const dataRef=useRef<Status|null>(null);
  useEffect(()=>{dataRef.current=data;},[data]);
  const [reconectando,setReconectando]=useState(false);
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
  useEffect(()=>{let active=true;let t:ReturnType<typeof setInterval>|null=null;async function read(){try{const r=await fetch('/api/forex/relay/command',{cache:'no-store'});if(r.status===404){if(t)clearInterval(t);return;}if(!r.ok)return;const j=await r.json();const row=j.commands?.find((x:any)=>x.kind==='pause'||x.kind==='unpause');if(active)setLastPause(row??null);}catch{}}read();t=setInterval(read,15000);return()=>{active=false;if(t)clearInterval(t);};},[]);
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
  // Revisao segura do HALT (bug 1): dois passos no banner. O servidor
  // local reprova motivo nao migravel, HALT trocado (hash), audit nao
  // limpo, parada do dono e REAL ativo; arquiva sem apagar. No relay
  // remoto a rota local nao existe e a mensagem diz isso.
  const [haltBusy,setHaltBusy]=useState(false);
  const [haltConfirm,setHaltConfirm]=useState(false);
  async function revisarHalt(){
    if(!haltConfirm){setHaltConfirm(true);return;}
    setHaltBusy(true);setStopMsg(null);
    try{
      const r0=await fetch('/config/halt/revisao',{cache:'no-store'});
      const rev=await r0.json().catch(()=>null);
      if(!r0.ok||!rev?.revisavel){
        setStopMsg('Revisão do HALT indisponível: abra o painel local do PC e confira se não há operação pendente.');
        return;
      }
      const r=await fetch('/config/halt/revisar',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({confirmar:true,motivo:rev.motivo,sha256:rev.sha256})});
      const j=await r.json().catch(()=>({}));
      setStopMsg(r.ok&&j.ok?'HALT arquivado sem apagar. Reinicie o Omni para o motor retomar em DEMO.':('Revisão recusada: '+(j.motivo||r.status)));
    }catch{setStopMsg('Revisão do HALT indisponível: abra o painel local do PC.');}
    finally{setHaltBusy(false);setHaltConfirm(false);}
  }
  useEffect(()=>{
    if(!parPronto)return;
    let disposed=false; let active:AbortController|null=null;
    async function refresh(){
      if(active)return; active=new AbortController();const control=active;
      const timer=setTimeout(()=>control.abort(),8000);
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
        try{const r0=await fetch(urlStatusContinuo(symbol,parAutomatico),{cache:'no-store',signal:control.signal});
          if(r0.ok){const v0=await r0.json();
            // Parciais 8/9: base sem linha/votos (200 marcado) e
            // descartada aqui e o painel cai para o relay, sem 404
            // em polling e sem sobrescrever votos com unavailable.
            // Bug 9: automatico aceita o par ancorado pelo backend.
            if(aceitaStatusLocal(v0,parAutomatico?null:symbol)
                &&FOREX_PARES.includes(v0.symbol as any)){value=v0;fonte='Contínuo DEMO · votos reais';}}}catch{}
        }
        if(!value){
          // v22x22: relay Supabase (Vercel) ANTES do journal local -
          // carrega os votos REAIS do continuo Windows.
          try{const [r1,r2]=await Promise.all([
            fetch('/api/forex/relay/status',{cache:'no-store',signal:control.signal}),
            fetch('/api/forex/relay/trades?limit=50',{cache:'no-store',signal:control.signal})]);
            if(r1.ok&&r2.ok){const sj=await r1.json();const tj=await r2.json();
              const parRelay=parAutomatico&&typeof sj?.agentes_par==='string'&&FOREX_PARES.includes(sj.agentes_par as any)?sj.agentes_par:symbol;
              const v2=adaptRelayStatus(sj,tj,parRelay,nowMs/1000);
              if(v2&&v2.schema_version===1&&v2.agents.length===11){value=v2;setUltimoSinal(p=>(p===null||v2.heartbeat_ts_epoch>p)?v2.heartbeat_ts_epoch:p);fonte=v2.status==='observed'?'Relay DEMO · votos reais (heartbeat vivo)':'Relay DEMO · ultimo registro';
                // v22x28: candles/stats do MESMO heartbeat.
                const cv=adaptRelayCandles(sj,parRelay);
                if(!disposed)setCandlesView(cv?{fonte:'relay',symbol:parRelay,candles:cv.candles,stats_dia:cv.stats_dia,status:v2.status}:null);}}}catch{}}
        if(!value&&!soRelay){try{const response=await fetch(`/api/forex/status?symbol=${symbol}`,{cache:'no-store',signal:control.signal});
          if(response.ok){const v1=await response.json();
            if(aceitaStatusLocal(v1,symbol)){value=v1;fonte='Fonte local conectada';}}}catch{}}
        // Sem fonte com voto neste poll: falha honesta que PRESERVA
        // o ultimo dado (nunca sucesso com null/unavailable por cima
        // dos votos - era a oscilacao do parcial bug 9).
        if(!value)throw new Error('unavailable');
        if(!disposed){if(parAutomatico&&typeof value.symbol==='string'&&FOREX_PARES.includes(value.symbol as any)&&value.symbol!==symbol)setSymbol(value.symbol);const comVotos=preservaVotos(dataRef.current,value,Date.now()/1000);const next=aplicaPoll({dado:dataRef.current,reconectando},{sucesso:true,dado:comVotos});setData(next.dado);setTemStatus(next.dado!==null);setReconectando(next.reconectando);setConnection(fonte);}
      }catch{if(!disposed){const next=aplicaPoll({dado:dataRef.current,reconectando},{sucesso:false,dado:null});setData(next.dado);setTemStatus(next.dado!==null);setReconectando(next.reconectando);setConnection('Reconectando');}}
      finally{clearTimeout(timer);if(active===control)active=null;}
    }
    const visivel=()=>{if(!document.hidden)refresh();};
    document.addEventListener('visibilitychange',visivel);
    setConnection('Conectando');refresh();
    const interval=setInterval(()=>{if(!document.hidden)refresh();},intervaloPoll(temStatus,FX_POLL_MS));
    return()=>{disposed=true;active?.abort();clearInterval(interval);document.removeEventListener('visibilitychange',visivel);};
  },[symbol,temStatus,parAutomatico,parPronto]);
  // v22x28: candles locais (state.json do launcher) - efeito proprio;
  // so consulta quando o status NAO veio do relay (relay ja trouxe os
  // candles no heartbeat acima). Ausente/velho = "sem dado".
  // Decisão registrada (06/12, Quest): com NEXT_PUBLIC_PAINEL_FONTE=relay
  // o painel NÃO chama /api/forex/candles (503 esperado na Vercel — a
  // rota lê o state.json do launcher no PC).
  useEffect(()=>{
    if(pulaRotasLocais(process.env.NEXT_PUBLIC_PAINEL_FONTE))return;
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
  const observed=data?.source==='relay' ? heartbeatVivo(data.heartbeat_ts_epoch,nowMs/1000) : data?.status==='observed';
  const voters=agents.filter(a=>a.role==='vote');
  const call=voters.filter(a=>observed&&a.status==='observed'&&a.direction==='CALL').length;
  const put=voters.filter(a=>observed&&a.status==='observed'&&a.direction==='PUT').length;
  // Bug 9: numerador e denominador vem do backend. quorum_dir da
  // mesma linha dos votos conta todos os direcionais disponiveis;
  // recontar so role=vote excluía gate/modificador e divergia do log.
  // Sem quorum_dir (build antigo), fallback honesto = recontagem.
  const quorumBackend=typeof data?.quorum_dir==='number'&&Number.isInteger(data.quorum_dir)&&data.quorum_dir>=0&&data.quorum_dir<=11?data.quorum_dir:null;
  const quorumNum=observed&&quorumBackend!==null?quorumBackend:call+put;
  const quorumTxt=`${quorumNum}/5`;
  // v22x23 (decisão registrada): no caminho relay os rotulos vem SO do
  // heartbeat (estado_robo/conta_demo_autenticada/contrato_aberto);
  // campo ausente = 'sem dado do relay', NUNCA bloqueado/pausado.
  const ehRelay=data?.source==='relay';
  const estadoRobo=ehRelay?(data?.estado_robo??null):null;
  const haltInfo=haltView(observed?estadoRobo:null,data?.halt_reason,data?.heartbeat_ts_epoch);
  const haltMeasurementInfo=haltInfo&&!data?.real_somente_leitura&&data?.conta!=='REAL'
    ? haltMeasurement(haltInfo.code,data?.halt_details) : null;
  // Estado de rede do launcher (relay, chave ADITIVA): banner de aviso
  // quando o launcher esta sem rede e tentando de novo; so com heartbeat
  // vivo (sem conexao com o PC ja tem rotulo proprio). Precedencia do
  // banner: HALT > REAL somente leitura > rede > pausado.
  const rede=redeEstado(data?.rede??null,data?.rede_desde??null,Math.floor(nowMs/1000));
  const mostraRede=observed&&rede.semRede;
  const redeTxt=rede.haSegundos===null?'Sem conexão com a Deriv. O motor tenta de novo sozinho.':rede.haSegundos<60?`Sem conexão com a Deriv há ${rede.haSegundos}s. O motor tenta de novo sozinho.`:`Sem conexão com a Deriv há ${Math.floor(rede.haSegundos/60)} min. O motor tenta de novo sozinho.`;
  const pauseFromCommand=!!lastPause&&lastPause.kind==='pause'&&(lastPause.ts>(data?.heartbeat_ts_epoch??0)||!['operando','pausado','halt'].includes(data?.estado_robo??''));
  const offerResume=!haltInfo&&((observed&&data?.estado_robo==='pausado')||pauseFromCommand);
  // decisão registrada: sem dado ou heartbeat velho = SEM CONEXAO, nunca estado velho.
  const rotRobo=rotuloRobo({temDado:data!==null,ehRelay,vivo:observed,estado:estadoRobo,execucaoPermitida:data?.execution_allowed,ultimoSinalEpoch:ehRelay&&typeof (data as any)?.heartbeat_ts_epoch==='number'?(data as any).heartbeat_ts_epoch:ultimoSinal});
  // ui/painel-novo (restaura rótulos de honestidade, decisão registrada):
  // deriv/token honesto: no caminho local o journal e readonly, entao o
  // status Deriv/token NAO e comprovado; no relay vem do heartbeat
  // (conta_demo_autenticada). Mesma logica do painel v7.
  const derivRotulo=ehRelay?(data?.conta_demo_autenticada===true?'DEMO autenticada (relay)':data?.conta_demo_autenticada===false?'DEMO sem saldo confirmado':'Sem dado do relay'):'Não comprovado (readonly)';
  // Conta em uso: DEMO, salvo REAL somente leitura (liquidando
  // contrato REAL aberto). O toggle chama onToggleConta (STUB).
  const contaAtual=data?.real_somente_leitura?'REAL':(data?.conta??'DEMO');
  const parExibicao=data?.symbol??symbol;

  // v22x28: stats da faixa (maquete v7). Fonte unica de resultado/
  // trades = stats_dia (state.json local ou heartbeat relay); saldo e
  // parada automatica NAO tem fonte real = "sem dado". O limite diario
  // tem fonte real (item 9, relay) — ver limiteDiarioTxt abaixo.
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
  // item 9: LIMITE DIARIO = valor configurado (relay, odt-config.json)
  // + acumulado do dia (stats_dia.resultado_dia) + estado derivado
  // 'limite atingido' (resultado_dia <= -limite). Sem relay o status
  // local nao publica o limite = 'sem dado' (nunca 'sem limite' sem
  // prova); com relay e limite null = DESLIGADO = 'sem limite'.
  const limiteDiario=limiteDiarioEstado(data?.limite_perda_diaria_usd, stats?.resultado_dia ?? null);
  const limiteDiarioTxt=!ehRelay ? 'sem dado' : !limiteDiario.configurado ? 'sem limite' : `US$ ${data?.limite_perda_diaria_usd}${stats&&stats.resultado_dia!==null?` · dia ${moneyBR(stats.resultado_dia)}`:''}${limiteDiario.atingido?' · limite atingido':''}`;
  const candlesDoSimbolo=(candlesView&&candlesView.symbol===symbol&&candlesView.status==='observed')?candlesView.candles:[];
  const ultimoClose=candlesDoSimbolo.length?candlesDoSimbolo[candlesDoSimbolo.length-1][4]:null;
  // placar breakeven (so tela, leitura do odt_trades; zero motor): por par E total
  const placarPar=placarBreakeven(((history?.operations||[]) as Array<Record<string,unknown>>).filter((r)=>r.symbol===symbol));
  const placarTotal=placarBreakeven(placarTotalRows);
  const feedAtrasoTxt=(()=>{if(!candlesDoSimbolo.length)return null;const fim=candlesDoSimbolo[candlesDoSimbolo.length-1][0]+900;const s=Math.max(0,Math.floor(nowMs/1000-fim));return s<90?`há ${s}s`:`há ${Math.floor(s/60)} min`;})();
  // Consenso: confianca consolidada (Atlas) + direcao da maioria.
  const consensoConf=observed&&typeof data?.atlas.confidence==='number'?data.atlas.confidence:null;
  const consensoDir=call>put?'CALL':put>call?'PUT':null;
  // bug 9: com votos observados e sem maioria direcional o consenso
  // real e ESPERAR (sem quorum), nao 'aguardando' - aguardando e so
  // sem voto nenhum. Maioria sem confianca do Atlas mostra a direcao.
  const votosObservados=voters.filter(a=>observed&&a.status==='observed').length;
  const consensoTxt=consensoConf!==null&&consensoDir?`${consensoConf.toFixed(2).replace('.',',')} ${consensoDir}`:consensoDir?consensoDir:votosObservados>0?'ESPERAR':'aguardando';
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
  const pill=pillRobo({semConexao:rotRobo.semConexao,textoSemConexao:rotRobo.texto,halt:!!haltInfo,pausado:offerResume,observado:observed});
  const pillTxt=pill.texto;
  const pillDot=pill.dot;

  // ui/painel-novo (decisão 15:29 + rodada 3, item 4): a coluna mostra
  // SO o numero (ex.: 0.68), como na referencia — sem "CALL · 68%".
  // A cor do numero e da COLUNA (teal na esquerda, vermelho/rosa na
  // direita), como na referencia; a direcao ao vivo segue no tooltip
  // do cartao. Rotulos (Filtro/ajuste/Indisponivel) nao tem cor.
  // ABSTAIN (#270/#279): votante sem direcao/confianca MAS com
  // reason_code de abstencao (lib/abstain-painel) NAO e indisponivel
  // — e abstencao deliberada com motivo. A bolha mostra ABSTAIN e o
  // motivo vai no tooltip do cartao. Sem dado vivo (heartbeat velho)
  // segue Indisponível, nunca ABSTAIN de ciclo velho.
  function bolha(a:Agent, lado:'esq'|'dir'){
    const obs=observed&&a.status==='observed';
    if(a.role==='gate')return <span className="v7-agente-bolha">Filtro</span>;
    if(a.role==='confidence_modifier')return <span className="v7-agente-bolha">ajuste</span>;
    if(a.role==='filter')return <span className="v7-agente-bolha">Filtro</span>;
    if(obs&&a.direction==='ESPERAR')return <span className="v7-agente-bolha">ESPERAR</span>;
    if(obs&&typeof a.confidence==='number')return <span className={'v7-agente-bolha num '+(lado==='esq'?'esq':'dir')}>{a.confidence.toFixed(2)}</span>;
    if(obs&&a.direction)return <span className={'v7-agente-bolha num '+(lado==='esq'?'esq':'dir')}>—</span>;
    if(a.role==='vote'&&observed&&isAbstainReason(a.reason_code))return <span className="v7-agente-bolha">ABSTAIN</span>;
    return <span className="v7-agente-bolha">Indisponível</span>;
  }
  function cartaoAgente(id:string,lado:'esq'|'dir'){
    const a=porId[id];
    if(!a)return null;
    // ui/painel-novo (rodada 3, item 4): arco colorido pela COLUNA
    // (teal na esquerda, vermelho/rosa na direita), como na referencia.
    const ico=<span className={'v7-agente-ico '+(lado==='esq'?'esq':'dir')} aria-hidden="true"><ArcoAgente glifo={GLIFO[a.name]||'○'} /></span>;
    const txt=<span className="v7-agente-txt"><b>{a.name}</b><small>{ROTULO_CURTO[a.name]||a.role}</small></span>;
    // ui/painel-novo (restaura v7-pets, discreto): motivo (reason_code)
    // e peso no tooltip do cartao — a tela principal nao muda nada
    // visualmente; o detalhe completo mora na engrenagem (/config).
    const obs=observed&&a.status==='observed';
    const titulo=[a.name,
      obs&&a.direction?`${a.direction}${typeof a.confidence==='number'?' · '+a.confidence.toFixed(2):''}`:null,
      a.role==='vote'&&observed&&isAbstainReason(a.reason_code)?`abstain: ${rotuloAbstain(a.reason_code)}`:obs&&a.reason_code?`motivo: ${a.reason_code}`:null,
      a.peso!=null?`peso ${a.peso}`:null].filter(Boolean).join(' · ');
    return <article key={a.id} className={'v7-agente v7-glass'+(lado==='dir'?' dir':'')} title={titulo}>
      {lado==='esq'?<>{ico}{txt}{bolha(a,lado)}</>:<>{bolha(a,lado)}{txt}{ico}</>}
    </article>;
  }

  return <section className="v7" aria-label="Omni Day Trade, painel Forex">
    <div className="v7-stage"><div className="v7-art" aria-hidden="true"/>
    {/* ui/painel-novo (rodada 3, item 10): decoracao esquerda = rede de
        pontos teal (como na referencia), discreta. */}
    <svg className="v7-deco-malha" viewBox="0 0 220 130" aria-hidden="true">
      <g stroke="rgba(45,212,191,.32)" strokeWidth="1" fill="none">
        <path d="M15 115 L60 70 L105 95 L160 45 L205 65 M60 70 L95 30 L140 60 M105 95 L150 120 M95 30 L140 60 L160 45 M15 115 L40 80 M150 120 L205 65 M40 80 L95 30" />
      </g>
      <g fill="rgba(45,212,191,.75)">
        <circle cx="15" cy="115" r="3" /><circle cx="60" cy="70" r="3" /><circle cx="105" cy="95" r="3" /><circle cx="160" cy="45" r="3" /><circle cx="205" cy="65" r="3" /><circle cx="95" cy="30" r="3" /><circle cx="140" cy="60" r="3" /><circle cx="150" cy="120" r="3" /><circle cx="40" cy="80" r="2.5" />
      </g>
    </svg>
    {/* ui/painel-novo (rodada 3, item 10): decoracao direita = grafico
        de area com eixos (como na referencia), discreto. */}
    <svg className="v7-deco-tend" viewBox="0 0 200 110" aria-hidden="true">
      <g stroke="rgba(148,163,184,.30)" strokeWidth="1" fill="none">
        <line x1="28" y1="8" x2="28" y2="92" /><line x1="28" y1="92" x2="196" y2="92" />
      </g>
      <g fill="rgba(148,163,184,.55)" fontSize="7" fontFamily="OmniInter,system-ui,sans-serif">
        <text x="24" y="32" textAnchor="end">15%</text><text x="24" y="58" textAnchor="end">10%</text><text x="24" y="84" textAnchor="end">5%</text>
        <text x="40" y="104" textAnchor="middle">Jan</text><text x="85" y="104" textAnchor="middle">Mar</text><text x="130" y="104" textAnchor="middle">Mai</text><text x="175" y="104" textAnchor="middle">Jul</text>
      </g>
      <path d="M28,78 L55,60 L82,66 L110,44 L138,52 L165,28 L192,34 L192,92 L28,92 Z" fill="rgba(45,212,191,.12)" stroke="none" />
      <polyline points="28,78 55,60 82,66 110,44 138,52 165,28 192,34" fill="none" stroke="rgba(45,212,191,.55)" strokeWidth="1.4" />
      <polyline points="28,86 55,76 82,80 110,64 138,70 165,54 192,58" fill="none" stroke="rgba(148,163,184,.4)" strokeWidth="1" />
    </svg>
    <div className="v7-screen">
      {/* ui/modo-real-avisos: faixa REAL (so em REAL) + aviso de reinicio.
          Componentes, nao tags DOM: a guarda de filhos do grid so conta
          tags; ambos sao position:absolute/fixed, fora do fluxo — nao
          mexem no grid nem na geometria da referencia em DEMO. */}
      <FaixaRealAtivo conta={contaAtual} />
      <ReinicioAviso reinicio={data?.reinicio} />
      <header className="v7-top">
        <div className="v7-brand"><img className="v7-brand-icon" src="/apple-touch-icon.png" alt=""/><div><b>Omni Day Trade</b></div></div>
        <div className="v7-pill" role="status" title="Estado real do motor."><span className={pillDot} aria-hidden="true"/> {pillTxt}{reconectando&&<small> · Reconectando</small>}</div>
        <div className="v7-modes">
          <div className="v7-toggle-conta" role="group" aria-label="Conta">
            <button type="button" className={contaAtual==='DEMO'?'on':''} onClick={()=>onToggleConta('DEMO')} title="Conta DEMO — um clique; a troca para REAL entra no PR de proteções em REAL.">DEMO</button>
            <button type="button" className={contaAtual==='REAL'?'on on-real':''} onClick={()=>onToggleConta('REAL')} title="Conta REAL — um clique; a troca para REAL entra no PR de proteções em REAL.">REAL</button>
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
        {/* ui/painel-novo (rodada 3, item 5): ordem da referencia —
            Raiden, Tokei, Azathoth, Atlas, Consenso, Yami (o Consenso
            vem ANTES do Yami). O 'contra' (Yami) e pulado no map e
            renderizado depois do cartao de Consenso. */}
        {COL_DIR.map(id=>id==='contra'?null:cartaoAgente(id,'dir'))}
        {/* Bug 9: X/5 = votos direcionais observados sobre o limiar
            minimo do backend (quorum_dir), igual ao log. */}
        <article className="v7-agente v7-glass dir" key="quorum" title="11 agentes · quorum minimo de 5 votos direcionais">
          <span className="v7-agente-bolha num dir">{quorumTxt}</span>
          <span className="v7-agente-txt"><b>Consenso</b><small>Quorum</small></span>
          <span className="v7-agente-ico dir" aria-hidden="true"><ArcoAgente glifo="◐" /></span>
        </article>
        {cartaoAgente('contra','dir')}
      </aside>

      <div className="v7-centro-head">
        <div className="v7-ch-bloco"><small>SALDO DEMO</small><b className={saldo===null?'espera':saldoAntigo?'v7-saldo-antigo':undefined}>{saldo!==null?`$${saldo.toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2})}`:'sem dado'}</b></div>
        <div className="v7-ch-consenso"><small>CONSENSO</small><b className={consensoConf!==null&&consensoDir?undefined:'espera'}>{consensoConf!==null&&consensoDir?<>{consensoConf.toFixed(2).replace('.',',')} <span className={'v7-consenso-dir '+(consensoDir==='CALL'?'call':'put')}>{consensoDir}</span></>:consensoTxt}</b>
          {consensoConf!==null&&consensoDir?<div className="v7-consenso-barra" role="img" aria-label={`Consenso ${consensoTxt}`}><span className={consensoDir==='CALL'?'teal':'red'} style={{width:`${Math.round(consensoConf*100)}%`}}/><span className={consensoDir==='CALL'?'red':'teal'} style={{width:`${Math.round((1-consensoConf)*100)}%`}}/></div>:<div className="v7-consenso-barra vazia"><span style={{width:'100%'}}/></div>}
        </div>
        {/* ui/painel-novo (rodada 3, item 7): sessoes maiores e mais
            apagadas, espacadas, como na referencia. bug 13: estado e
            horario reais por praca (fuso de cada centro), nao rotulo
            estatico. */}
        <div className="v7-ch-sessoes" title={sessoesPainel(nowMs).map(s=>`${s.id}: ${s.aberta?'aberta':'fechada'}, sessao ${s.horario} no horario da praca, agora ${s.horaLocal} la`).join(' · ')}><small>{rotuloSessoes(nowMs)}</small></div>
        <div className="v7-ch-bloco direita"><small>HOJE</small><b className={stats&&stats.resultado_dia!==null?(stats.resultado_dia<0?'v7-neg':undefined):'espera'}>{stats&&stats.resultado_dia!==null?moneyBR(stats.resultado_dia):'sem dado'}</b></div>
      </div>

      <article className="v7-chart v7-glass">
        <div className="v7-chart-head">
          <b className="v7-par">{rotuloPar(parExibicao)}</b>
          <span className="v7-m15">M15</span>
          {chipDir&&<span className={'v7-chip '+(chipDir==='CALL'?'call':'put')}>{chipDir}{chipStake!==null?` · $${chipStake}`:''}</span>}
          <span className="v7-source" role="status">{ultimoClose!==null?ultimoClose.toFixed(5):''}</span>
        </div>
        <div className="v7-plot">
          <div className="v7-globo" aria-hidden="true" />
          {haltInfo?<div className="v7-halt-minimal" role="alert"><b>HALT: {haltInfo.cause}</b>{haltInfo.code&&!haltInfo.cause.includes(haltInfo.code)?<span>Motivo: {haltInfo.code}</span>:null}{haltInfo.hora?<span>Atualizado às {haltInfo.hora}</span>:null}<span>Próximo passo: {haltInfo.next}</span>{haltMeasurementInfo?<span>Valor no disparo: {haltMeasurementInfo.observed}{haltMeasurementInfo.limit?` · Limite: ${haltMeasurementInfo.limit}`:null}</span>:null}{haltMigravel(haltInfo.code)&&!data?.real_somente_leitura&&data?.conta!=='REAL'?<button type="button" className="v7-pausa" disabled={haltBusy} onClick={revisarHalt} title="Arquiva este HALT sem apagar, só com nenhuma operação pendente provada no PC local. Não limpa outros HALTs nem a parada do dono.">{haltBusy?'Revisando…':haltConfirm?'Confirmar arquivamento do HALT':'Revisar HALT (arquivar sem apagar)'}</button>:null}</div>
          :data?.real_somente_leitura?<div className="v7-halt-minimal" role="status"><b>CONTA REAL · SOMENTE LEITURA</b><span>Liquidando contrato REAL aberto. Nenhuma compra nova na conta REAL sem clique. Volta sozinho para DEMO.</span></div>
          :mostraRede?<div className="v7-rede-minimal" role="alert"><b>Sem rede, tentando de novo</b><span>{redeTxt}</span></div>
          :offerResume?<div className="v7-halt-minimal" role="alert"><b>MOTOR PAUSADO</b><span>Retome no botão RETOMAR. Nenhuma operação nova é aberta.</span></div>:null}
          {candlesDoSimbolo.length?<CandleChart candles={candlesDoSimbolo}/>:<div className="v7-empty"><span>◈</span><b>Gráfico em preparação</b><p>{candlesView?.status==='stale'?'Aguardando novos candles.':'Aguardando os primeiros candles do motor.'}</p><small>Aguardando os candles reais do motor. Assim que o primeiro registro chegar, o gráfico aparece aqui.</small></div>}
        </div>
      </article>

      {/* ui/painel-novo (#153, 21e7d5d): a referencia tem 2 grupos de 3
          icones nas pontas da barra de stats (esq.: grafico, prancheta,
          montanhas; dir.: lista, circulo-seta, nuvem). Avaliados e NAO
          restaurados: nenhum tem dado/funcao real no preview. Relay, feed
          e erros ja aparecem no rodape (v7-footer); backup so existe no PC
          local (BackupLinha rende nada sem dado); nao ha view de logs nem
          funcao de navegacao que justifique os demais. Icone sem dado real
          nao entra fingindo (decisao registrada). Se surgir funcao real, o
          icone entra com dado. */}
      <div className="v7-stats v7-glass">
        <div><small>SALDO ATUAL</small><b className={saldoAntigo?'v7-saldo-antigo':undefined}>{saldo!==null?`$${saldo.toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2})}`:'sem dado'}</b>{saldo!==null&&saldoHora!==null&&<small className="v7-saldo-hora">{saldoAntigo?'antigo · ':''}atualizado às {saldoHora}</small>}</div>
        <div><small>PAYOUT ATUAL</small><b>{payoutAtual!==null?payoutAtual.toFixed(2).replace('.',','):'sem dado'}</b></div>
        <div><small>RESULTADO DIA</small><b className={stats&&stats.resultado_dia!==null&&stats.resultado_dia<0?'v7-neg':undefined}>{stats&&stats.resultado_dia!==null?moneyBR(stats.resultado_dia):'sem dado'}</b></div>
        <div><small>TRADES DIA</small><b>{stats&&stats.trades_dia!==null?String(stats.trades_dia):'sem dado'}</b></div>
        <div><small>PLACAR DIA</small><b>{stats&&typeof stats.wins_dia==='number'&&typeof stats.losses_dia==='number'?`${stats.wins_dia}W · ${stats.losses_dia}L`:'sem dado'}</b></div>
        <div><small>TOTAL ACERTO</small><b>{acertoTotal!==null?pctBR(acertoTotal):'sem dado'}</b></div>
        <div title="Taxa de acerto do par vs breakeven da corretora (1/(payout/stake) médio). Taxa histórica não é garantia."><small>BREAKEVEN PAR</small><b>{placarPar.breakeven!==null?pctBR(placarPar.breakeven):'sem dado'}</b></div>
        <div title="Taxa de acerto de todos os pares vs breakeven da corretora (1/(payout/stake) médio). Taxa histórica não é garantia."><small>BREAKEVEN TOTAL</small><b>{placarTotal.breakeven!==null?pctBR(placarTotal.breakeven):'sem dado'}</b></div>
        {/* item 9: limite diario configurado (relay) + acumulado do dia
            + estado 'limite atingido' derivado no painel; 'sem limite'
            so quando o relay confirma DESLIGADO, 'sem dado' sem relay.
            A parada automatica segue sem fonte real (STUB). */}
        <div title={limiteDiario.atingido?'Limite diário de perda atingido':ehRelay?(limiteDiario.configurado?`Limite diário de perda: US$ ${data?.limite_perda_diaria_usd}`:'Sem limite de perda diário'):'Limite diário sem dado do relay'}><small>LIMITE DIÁRIO</small><b className={limiteDiario.atingido?'v7-neg':undefined}>{limiteDiarioTxt}</b></div>
        <div title="Parada automática desligada em DEMO"><small>PARADA AUTO</small><b>desligada</b></div>
      </div>

      {/* ui/painel-novo (rodada 3, item 9): rodape em pilulas de vidro
          (como na referencia): erros + onda numa pilula longa, Backup e
          versao em pilulas separadas a direita. */}
      <footer className="v7-footer">
        <span className="v7-footer-pill v7-footer-pill-erros">
          <span className="v7-footer-erros">● Erros do motor: {errosTxt} · {relayTxt}{feedAtrasoTxt?` · feed ${feedAtrasoTxt}`:''}</span>
          <svg className="v7-onda" viewBox="0 0 440 24" preserveAspectRatio="none" aria-hidden="true">
            {ONDA_ALTURAS.map((h,i)=>(<line key={i} x1={i*10+5} x2={i*10+5} y1={12-h/2} y2={12+h/2} stroke="rgba(45,212,191,.55)" strokeWidth="1.4" />))}
          </svg>
        </span>
        <span className="v7-footer-dir"><BackupLinha/><b className="v7-footer-pill" title={derivRotulo}>{VERSAO.rotulo} · {contaAtual}</b></span>
      </footer>
    </div>
    {confirmStop&&<div className="v7-dialog-back" role="presentation" onClick={()=>!stopBusy&&setConfirmStop(false)}><div className="v7-dialog v7-glass" role="alertdialog" aria-modal="true" aria-label="Confirmar parada de tudo" onClick={e=>e.stopPropagation()}><h2>■ PARAR TUDO</h2><p>{ehRelay?'Enfileirar comando STOP assinado (HMAC) no relay. O motor Windows cria STOP_DONO persistente no próximo polling e para de abrir operações DEMO.':'Criar STOP_DONO no app local. O launcher interrompe o contínuo DEMO no próximo ciclo (<=5s) e não abre novas operações.'}</p><p>Contrato eventualmente aberto liquida até o fim (settlement não é cancelado).</p><div className="v7-dialog-actions"><button type="button" className="v7-parar" disabled={stopBusy} onClick={()=>pararTudo(ehRelay)}>{stopBusy?'Enviando…':'Confirmar parada'}</button><button type="button" disabled={stopBusy} onClick={()=>setConfirmStop(false)}>Cancelar</button></div></div></div>}
    {stopMsg&&<div className={'v7-stopmsg v7-glass'+(stopRealErro?' v7-stopmsg-erro':'')} role={stopRealErro?'alert':'status'}>{stopMsg}<button type="button" onClick={()=>setStopMsg(null)}>✕</button></div>}
    </div>
  </section>;
}
