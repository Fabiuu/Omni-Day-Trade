// Passo 1 da confirmacao dupla: valida stake/limite e devolve um token
// assinado de curta duracao. NAO enfileira nada.
import { NextRequest, NextResponse } from 'next/server';
import { requireOwner, csrfFailure } from '../../../../../lib/panel-auth';
import { habilitado, envRelay, parametrosValidos, tokenIntencao } from '../../../../../lib/relay-real';

export const dynamic = 'force-dynamic';

export async function POST(request: NextRequest) {
  const deny = await requireOwner(request);
  if (deny) return deny;
  const csrf = csrfFailure(request);
  if (csrf) return csrf;
  const env = envRelay();
  if (!habilitado() || !env) {
    return NextResponse.json({detail:'REAL pelo site desabilitado'},{status:503});
  }
  let body: {stake_usd?: unknown; limite_usd?: unknown} = {};
  try { body = await request.json(); } catch {
    return NextResponse.json({detail:'JSON invalido'},{status:400});
  }
  if (!parametrosValidos(body.stake_usd, body.limite_usd)) {
    return NextResponse.json({detail:'Stake/limite invalidos'},{status:400});
  }
  const ts = Math.floor(Date.now() / 1000);
  const token = tokenIntencao(env.segredo, ts, String(body.stake_usd), String(body.limite_usd));
  return NextResponse.json({intencao_ts: ts, intencao_token: token},
                           {headers:{'Cache-Control':'no-store'}});
}
