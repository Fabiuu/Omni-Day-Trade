// Passo 2: so enfileira real_ativar com token valido (3..100 s), as
// duas confirmacoes literais e os MESMOS stake/limite do passo 1.
// O payload NAO leva PIN; o PC o le do cofre.
import { NextRequest, NextResponse } from 'next/server';
import { requireOwner, csrfFailure } from '../../../../../lib/panel-auth';
import { habilitado, envRelay, parametrosValidos, tokenOk, enfileirar,
         CONFIRMACAO, INTENCAO_MIN_S, INTENCAO_MAX_S } from '../../../../../lib/relay-real';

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
  let b: Record<string, unknown> = {};
  try { b = await request.json(); } catch {
    return NextResponse.json({detail:'JSON invalido'},{status:400});
  }
  if (!parametrosValidos(b.stake_usd, b.limite_usd)) {
    return NextResponse.json({detail:'Stake/limite invalidos'},{status:400});
  }
  if (b.confirmacao_1 !== CONFIRMACAO || b.confirmacao_2 !== CONFIRMACAO) {
    return NextResponse.json({detail:'Confirmacao dupla ausente'},{status:400});
  }
  const its = b.intencao_ts;
  const agora = Math.floor(Date.now() / 1000);
  if (typeof its !== 'number' || !Number.isInteger(its)
      || agora - its < INTENCAO_MIN_S || agora - its > INTENCAO_MAX_S) {
    return NextResponse.json({detail:'Intencao expirada ou imediata demais'},{status:400});
  }
  if (typeof b.intencao_token !== 'string'
      || !tokenOk(env.segredo, its, String(b.stake_usd), String(b.limite_usd), b.intencao_token)) {
    return NextResponse.json({detail:'Token de intencao invalido'},{status:400});
  }
  const ok = await enfileirar(env, 'real_ativar', {
    stake_usd: b.stake_usd, limite_usd: b.limite_usd,
    confirmacao_1: CONFIRMACAO, confirmacao_2: CONFIRMACAO, intencao_ts: its});
  if (!ok) return NextResponse.json({detail:'Fila Supabase indisponivel'},{status:503});
  return NextResponse.json({queued: true}, {headers:{'Cache-Control':'no-store'}});
}
