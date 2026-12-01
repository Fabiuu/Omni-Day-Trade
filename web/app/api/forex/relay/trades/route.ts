// v22x4 commit 10: leitura das ordens DEMO gravadas pelo relay do
// motor (tabela odt_trades, projeto omni-day-trade-relay). Mesma
// proteção das demais rotas: sessão do dono obrigatória.
import { NextRequest, NextResponse } from 'next/server';
import { requireOwner } from '../../../../../lib/panel-auth';

export const dynamic = 'force-dynamic';

export async function GET(request: NextRequest) {
  const deny = await requireOwner(request);
  if (deny) return deny;
  const url = (process.env.SUPABASE_URL || '').replace(/\/+$/, '');
  const key = process.env.SUPABASE_SERVICE_ROLE_KEY || '';
  if (!url || !key) {
    return NextResponse.json({detail:'Relay Supabase desabilitado (env ausente)'},{status:503});
  }
  const limit = Math.min(Number(request.nextUrl.searchParams.get('limit')) || 50, 200);
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 5000);
  try {
    const r = await fetch(
      `${url}/rest/v1/odt_trades?select=*&order=inserted_at.desc&limit=${limit}`,
      {headers:{apikey:key, Authorization:`Bearer ${key}`}, cache:'no-store', signal:controller.signal});
    if (!r.ok) throw new Error('unavailable');
    return NextResponse.json(await r.json(), {headers:{'Cache-Control':'no-store'}});
  } catch {
    return NextResponse.json({detail:'Fila Supabase indisponivel'},{status:503});
  } finally {
    clearTimeout(timer);
  }
}
