// v22x4 (decisão registrada, opcao (a); design assistente 22/11): enfileira um
// comando ASSINADO (HMAC-SHA256 de ts.nonce.kind.payload com
// ODT_RELAY_HMAC_SECRET) na tabela odt_commands; o Windows faz
// polling, verifica assinatura + janela de 300s + nonce inedito e so
// entao executa (v1: stop = STOP_DONO persistente; resume = remove).
// Default OFF: sem as 3 envs a rota responde 503. O segredo NUNCA
// sai da Vercel (so a assinatura vai para a fila).
import { NextRequest, NextResponse } from 'next/server';
import { requireOwner, csrfFailure } from '../../../../../lib/panel-auth';
import { recordPanelError, recentCommands } from '../../../../../lib/panel-errors-server';
import { createHmac, randomUUID } from 'crypto';

export const dynamic = 'force-dynamic';

// v22x36d (decisão registrada item 1): pause/unpause = pausa NORMAL
// (PAUSA_NORMAL no Windows, sem tocar o STOP_DONO); stop segue sendo
// a emergencia com sentinela sagrada; resume remoto segue RECUSADO
// pelo motor (so o clique humano no PC).
// v22x36f (registroitem 1): set_stake = valor da entrada
// (DEMO muda direto; a Deriv valida o min/max antes de ativar).
// item 9: set_limite_diario / set_limite_sessao = limites de perda
// manuais (sessao + diario) pelo painel; mesmo canal do stake, mesma
// regra (DEMO direto, REAL so por clique humano — verificado no relay,
// nao so na UI).
const KINDS = new Set(['stop', 'resume', 'pause', 'unpause', 'set_stake', 'set_limite_diario', 'set_limite_sessao', 'backtest']);

// Mesma canonicalizacao do motor (Python json.dumps ensure_ascii=True,
// sort_keys=True, separators=(',',':')): chaves ordenadas em TODO
// nivel, sem espacos, nao-ASCII escapado como \uXXXX. Numeros: manter
// payloads inteiros/strings (float 1.0 serializa diferente no Python).
function asc(s: string): string {
  return JSON.stringify(s).replace(/[\u007f-\uffff]/g, (c) =>
    '\\u' + c.charCodeAt(0).toString(16).padStart(4, '0'));
}
function canon(v: unknown): string {
  if (v === null || v === undefined) return 'null';
  if (Array.isArray(v)) return '[' + v.map(canon).join(',') + ']';
  if (typeof v === 'object') {
    const o = v as Record<string, unknown>;
    return '{' + Object.keys(o).sort()
      .map((k) => asc(k) + ':' + canon(o[k])).join(',') + '}';
  }
  if (typeof v === 'string') return asc(v);
  if (typeof v === 'boolean') return v ? 'true' : 'false';
  return String(v);
}

export async function POST(req: NextRequest) {
  const deny = await requireOwner(req);
  if (deny) return deny;
  const csrf = csrfFailure(req);
  if (csrf) return csrf;
  const url = (process.env.SUPABASE_URL || '').replace(/\/+$/, '');
  const key = process.env.SUPABASE_SERVICE_ROLE_KEY || '';
  const segredo = process.env.ODT_RELAY_HMAC_SECRET || '';
  if (!url || !key || !segredo.trim()) {
    return NextResponse.json({detail:'Relay Supabase desabilitado (env ausente)'},{status:503});
  }
  let body: {kind?: string; payload?: unknown} = {};
  try {
    body = await req.json();
  } catch {
    return NextResponse.json({detail:'JSON invalido'},{status:400});
  }
  const kind = String(body.kind || '');
  if (!KINDS.has(kind)) {
    return NextResponse.json({detail:'Comando desconhecido'},{status:400});
  }
  const payload = body.payload ?? {};
  // v22x36f: set_stake exige o valor como STRING no formato pinado
  // (canon HMAC identico no Python; o motor revalida shape e a Deriv
  // valida min/max antes de ativar).
  if (kind === 'set_stake') {
    const v = (payload as Record<string, unknown>).stake_usd;
    if (typeof v !== 'string' || !/^[0-9]{1,6}(\.[0-9]{1,2})?$/.test(v) || Number(v) <= 0) {
      return NextResponse.json({detail:'Formato de valor invalido'},{status:400});
    }
  }
  // item 9: set_limite_diario / set_limite_sessao exigem o valor como
  // STRING no formato pinado ("" = limpar/desligar), origem 'humano'
  // (clique do dono no painel) e confirmacao_ts (epoch do clique).
  // #228: a origem PROPRIA do limite (`<chave>_origem`) tambem e
  // obrigatoria ('humano'); a global `origem` e mantida (o relay atual
  // ainda le ela; a leitura por limite e fiação da Instinct). O relay
  // revalida formato, REAL e exclusividade; a rota so valida o shape
  // (fail-closed: sem origem/confirmacao nao enfileira).
  if (kind === 'set_limite_diario' || kind === 'set_limite_sessao') {
    const chave = kind === 'set_limite_diario' ? 'limite_perda_diaria_usd' : 'limite_perda_sessao_usd';
    const p = payload as Record<string, unknown>;
    const v = p[chave];
    if (typeof v !== 'string' || (v !== '' && (!/^[0-9]{1,6}(\.[0-9]{1,2})?$/.test(v) || Number(v) <= 0))) {
      return NextResponse.json({detail:'Formato de limite invalido'},{status:400});
    }
    if (p.origem !== 'humano') {
      return NextResponse.json({detail:'Origem invalida: limite so por clique humano no painel'},{status:400});
    }
    if (p[chave + '_origem'] !== 'humano') {
      return NextResponse.json({detail:'Origem propria do limite invalida: limite so por clique humano no painel'},{status:400});
    }
    const cts = p.confirmacao_ts;
    if (typeof cts !== 'number' || !Number.isInteger(cts) || cts <= 0) {
      return NextResponse.json({detail:'confirmacao_ts invalido'},{status:400});
    }
  }
  // item 6: backtest sob demanda; grafico e string '0'/'1' (canon HMAC).
  if (kind === 'backtest') {
    const g = (payload as Record<string, unknown>).grafico;
    if (g !== undefined && g !== '0' && g !== '1') {
      return NextResponse.json({detail:'Formato invalido'},{status:400});
    }
  }
  const ts = Math.floor(Date.now() / 1000);
  const nonce = randomUUID();
  const sig = createHmac('sha256', segredo)
    .update(`${ts}.${nonce}.${kind}.${canon(payload)}`)
    .digest('hex');
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 5000);
  try {
    const r = await fetch(`${url}/rest/v1/odt_commands`, {
      method:'POST',
      headers:{apikey:key, Authorization:`Bearer ${key}`,
               'Content-Type':'application/json', Prefer:'return=minimal'},
      body:JSON.stringify({ts, nonce, kind, payload, sig, ack:false}),
      signal:controller.signal});
    if (!r.ok) {
      await recordPanelError('WEB_ENQUEUE_HTTP','painel_comandos',`Supabase recusou enfileiramento: HTTP ${r.status}.`,'Confira o CHECK de kind e as credenciais server-side/RLS com o responsavel. Nao publique chaves.');
      return NextResponse.json({detail:`Fila Supabase recusou o comando (HTTP ${r.status})`,supabase_status:r.status},{status:502});
    }
    return NextResponse.json({queued:true, nonce, ts}, {headers:{'Cache-Control':'no-store'}});
  } catch {
    await recordPanelError('WEB_ENQUEUE_NETWORK','painel_comandos','Timeout ou rede ao enfileirar; execucao nao confirmada.','Confira a fila e o estado do PC antes de reenviar. Verifique conexao Vercel/Supabase.');
    return NextResponse.json({detail:'Fila Supabase indisponivel (rede/timeout, execucao nao confirmada)'},{status:503});
  } finally {
    clearTimeout(timer);
  }
}

export async function GET(req:NextRequest){const deny=await requireOwner(req);if(deny)return deny;const commands=await recentCommands();return commands?NextResponse.json({commands},{headers:{'Cache-Control':'no-store'}}):NextResponse.json({detail:'Confirmacao de comandos indisponivel'},{status:503});}
