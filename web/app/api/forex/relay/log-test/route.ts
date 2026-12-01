import { NextRequest, NextResponse } from 'next/server';
import { requireOwner, csrfFailure } from '../../../../../lib/panel-auth';
import { recordPanelError } from '../../../../../lib/panel-errors-server';
export const dynamic='force-dynamic';
// Fixed harmless self-test. No provider outage, command, token or arbitrary body.
export async function POST(request:NextRequest){
  const deny=await requireOwner(request);if(deny)return deny;
  const csrf=csrfFailure(request);if(csrf)return csrf;
  const ts=Math.floor(Date.now()/1000);
  await recordPanelError('WEB_LOG_SELFTEST','painel_autoteste','Teste controlado de persistencia do log; nenhuma falha real e nenhum comando ao PC.','Nenhuma acao necessaria. Registro de teste de persistencia.');
  const url=(process.env.SUPABASE_URL||'').replace(/\/+$/,'');const key=process.env.SUPABASE_SERVICE_ROLE_KEY;
  if(!url||!key)return NextResponse.json({persisted:false},{status:503});
  try{const r=await fetch(`${url}/rest/v1/odt_erros?papel=eq.WEB_LOG_SELFTEST&ts_epoch=gte.${ts-300}&select=papel,ts_epoch,corpo&order=ts_epoch.desc&limit=1`,{headers:{apikey:key,Authorization:`Bearer ${key}`},cache:'no-store',signal:AbortSignal.timeout(5000)});
    if(!r.ok)return NextResponse.json({persisted:false},{status:503});
    const rows=await r.json();return NextResponse.json({persisted:Array.isArray(rows)&&rows.length>0,rows},{headers:{'Cache-Control':'no-store'}});
  }catch{return NextResponse.json({persisted:false},{status:503});}
}
