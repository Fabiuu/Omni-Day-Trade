// Desligar o REAL pelo site (sempre permitido, fail-closed).
import { NextRequest, NextResponse } from 'next/server';
import { requireOwner, csrfFailure } from '../../../../../lib/panel-auth';
import { envRelay, enfileirar } from '../../../../../lib/relay-real';

export const dynamic = 'force-dynamic';

export async function POST(request: NextRequest) {
  const deny = await requireOwner(request);
  if (deny) return deny;
  const csrf = csrfFailure(request);
  if (csrf) return csrf;
  const env = envRelay();
  if (!env) return NextResponse.json({detail:'Relay desabilitado'},{status:503});
  const ok = await enfileirar(env, 'real_desativar', {});
  if (!ok) return NextResponse.json({detail:'Fila Supabase indisponivel'},{status:503});
  return NextResponse.json({queued: true}, {headers:{'Cache-Control':'no-store'}});
}
