// v22x4 (decisão registrada, opcao (a)): status do motor via fila Supabase
// (projeto NOVO, sa-east-1). A Vercel le o ultimo status que o Windows
// empurrou; o PC NUNCA abre porta. Default OFF: sem SUPABASE_URL +
// SUPABASE_SERVICE_ROLE_KEY a rota responde 503.
import { NextRequest, NextResponse } from 'next/server';
import { inferMotorDiagnostics } from '../../../../../lib/panel-errors-server';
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
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 5000);
  try {
    const r = await fetch(
      `${url}/rest/v1/odt_status?select=*&order=ts_epoch.desc&limit=1`,
      {headers:{apikey:key, Authorization:`Bearer ${key}`}, cache:'no-store', signal:controller.signal});
    if (!r.ok) throw new Error('unavailable');
    const rows = await r.json();
    if (!Array.isArray(rows) || rows.length === 0) {
      await inferMotorDiagnostics(null);
      return NextResponse.json({detail:'Sem status do motor ainda'},{status:404});
    }
    await inferMotorDiagnostics(rows[0]);
    return NextResponse.json(rows[0], {headers:{'Cache-Control':'no-store'}});
  } catch {
    return NextResponse.json({detail:'Fila Supabase indisponivel'},{status:503});
  } finally {
    clearTimeout(timer);
  }
}
