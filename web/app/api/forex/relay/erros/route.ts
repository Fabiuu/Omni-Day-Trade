// v22x4 commit 10: leitura dos erros recentes do motor gravados pelo
// relay (tabela odt_erros). Mesma proteção: sessão do dono.
import { NextRequest, NextResponse } from 'next/server';
import { requireOwner, ACCESS_COOKIE } from '../../../../../lib/panel-auth';
import { panelErrors, recentCommands } from '../../../../../lib/panel-errors-server';
import { escolheCredencialLeitura } from '../../../../../lib/credencial-leitura';

export const dynamic = 'force-dynamic';

export async function GET(request: NextRequest) {
  const deny = await requireOwner(request);
  if (deny) return deny;
  const url = (process.env.SUPABASE_URL || '').replace(/\/+$/, '');
  const cred = escolheCredencialLeitura({SUPABASE_SERVICE_ROLE_KEY: process.env.SUPABASE_SERVICE_ROLE_KEY, SUPABASE_ANON_KEY: process.env.SUPABASE_ANON_KEY}, request.cookies.get(ACCESS_COOKIE)?.value || '');
  if (!url || !cred) {
    return NextResponse.json({detail:'Relay Supabase desabilitado (env ausente)'},{status:503});
  }
  await recentCommands();
  const limit = Math.min(Number(request.nextUrl.searchParams.get('limit')) || 50, 200);
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 5000);
  try {
    const r = await fetch(
      `${url}/rest/v1/odt_erros?select=*&order=inserted_at.desc&limit=${limit}`,
      {headers:{apikey:cred.apikey, Authorization:`Bearer ${cred.bearer}`}, cache:'no-store', signal:controller.signal});
    if (!r.ok) throw new Error('unavailable');
    const rows=await r.json();
    return NextResponse.json([...rows,...panelErrors()], {headers:{'Cache-Control':'no-store','X-Erros-Modo':cred.modo}});
  } catch {
    if(panelErrors().length)return NextResponse.json(panelErrors(),{headers:{'Cache-Control':'no-store','X-Erros-Modo':'local-parcial'}});
    return NextResponse.json({detail:'Fila Supabase indisponivel'},{status:503});
  } finally {
    clearTimeout(timer);
  }
}
