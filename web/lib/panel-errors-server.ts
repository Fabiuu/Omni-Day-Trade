// Only fixed diagnostic codes and numeric HTTP statuses are stored. Never payloads, signatures or tokens.
export type PanelError={ts_epoch:number;papel:string;modelo:string;corpo:string};
const state=globalThis as typeof globalThis & { odtPanelErrors?:PanelError[];odtPanelErrorKeys?:Map<string,number> };
export function panelErrors(){return state.odtPanelErrors??[];}
export async function recordPanelError(code:string,module:string,message:string,solution:string,dedup=code){
  const now=Math.floor(Date.now()/1000);const keys=state.odtPanelErrorKeys??(state.odtPanelErrorKeys=new Map());
  if(now-(keys.get(dedup)??0)<300)return;keys.set(dedup,now);
  if(keys.size>500){for(const [key,ts] of Array.from(keys.entries()))if(now-ts>86400)keys.delete(key);}
  const row={ts_epoch:now,papel:code,modelo:module,corpo:`${code}: ${message} || SOLUCAO: ${solution}`};
  const ring=state.odtPanelErrors??(state.odtPanelErrors=[]);ring.push(row);if(ring.length>200)ring.shift();
  const url=(process.env.SUPABASE_URL||'').replace(/\/+$/,'');const key=process.env.SUPABASE_SERVICE_ROLE_KEY;
  if(!url||!key)return;
  try{const r=await fetch(`${url}/rest/v1/odt_erros`,{method:'POST',headers:{apikey:key,Authorization:`Bearer ${key}`,'Content-Type':'application/json',Prefer:'return=minimal'},body:JSON.stringify(row),signal:AbortSignal.timeout(3000)});
    if(r.ok){const i=ring.indexOf(row);if(i>=0)ring.splice(i,1);}
  }catch{/* Retain bounded process-local diagnostics if persistence is unavailable. */}
}
export const ACK_TIMEOUT_S=60;
export type CommandReceipt={nonce:string;kind:string;ts:number;ack:boolean;ack_result:string|null};
export async function recentCommands():Promise<CommandReceipt[]|null>{
  const url=(process.env.SUPABASE_URL||'').replace(/\/+$/,'');const key=process.env.SUPABASE_SERVICE_ROLE_KEY;if(!url||!key)return null;
  try{const r=await fetch(`${url}/rest/v1/odt_commands?select=nonce,kind,ts,ack,ack_result&order=ts.desc&limit=20`,{headers:{apikey:key,Authorization:`Bearer ${key}`},cache:'no-store',signal:AbortSignal.timeout(5000)});if(!r.ok)return null;const rows:CommandReceipt[]=await r.json();if(!Array.isArray(rows))return null;
    const now=Date.now()/1000;
    await Promise.all(rows.filter(x=>x.ack===false&&now-x.ts>ACK_TIMEOUT_S&&now-x.ts<86400).map(x=>recordPanelError('WEB_ACK_TIMEOUT','painel_comandos',`Comando ${['pause','unpause','stop','resume','set_stake','backtest'].includes(x.kind)?x.kind:'desconhecido'} sem confirmacao do PC apos ${ACK_TIMEOUT_S}s. Nao confirma execucao.`, 'Confira motor/relay e conexao no PC. Veja o estado publicado antes de reenviar; nao repita ordens as cegas.', 'ack:'+x.nonce)));
    return rows;
  }catch{return null;}
}

export async function inferMotorDiagnostics(row:Record<string,unknown>|null){
  const missing=[['atlas','WEB_NEXT_ATLAS','Atlas e confianca consolidada nao publicados pelo relay atual.'],['saude_fontes','WEB_NEXT_HEALTH','Saude de FXNewsBias/COT/GDELT/Fed/Myfxbook/BLS/Eurostat nao publicada pelo relay atual.']];
  await Promise.all(missing.filter(([field])=>!row||row[field]===undefined).map(([,code,text])=>recordPanelError(code,'proxima_versao_motor',text,'Proxima versao: acrescentar telemetria no motor/relay e schema, com timestamp/estado por fonte. Preservar 356cad03.')));
  if(!row||typeof row.ts_epoch!=='number'||Date.now()/1000-row.ts_epoch>120)await recordPanelError('WEB_HEARTBEAT_STALE','painel_relay','Heartbeat ausente ou sem atualizacao ha mais de 120s. Estado do motor nao confirmado.','Confira motor/relay, rede e tarefa do Windows. Nao inferir pausa nem execucao pela ausencia de heartbeat.');
}
