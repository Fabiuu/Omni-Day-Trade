// v22x36f (registroitem 1): valor da entrada pelo painel
// LOCAL. Proxy loopback para a rota dedicada do stop-server
// (/forex/demo/stake), que grava stake_usd_pendente no odt-config.json;
// a DERIV valida (proposal de leitura no stake_watch do motor) e so
// entao o valor vira ativo. Mesma fila do comando remoto set_stake.
// NUNCA toca STOP_DONO; loopback only.
import { NextRequest, NextResponse } from 'next/server';
import { requireOwner, csrfFailure } from '../../../../lib/panel-auth';

export const dynamic = 'force-dynamic';
const FORMATO = /^[0-9]{1,6}(\.[0-9]{1,2})?$/;

export async function POST(request: NextRequest) {
  const deny = await requireOwner(request);
  if (deny) return deny;
  const csrf = csrfFailure(request);
  if (csrf) return csrf;
  if (process.env.OMNIDAYT_DEMO_STOP_BRIDGE !== '1') {
    return NextResponse.json({detail:'Ponte dedicada desabilitada (flag OFF)'},{status:503});
  }
  let valor = '';
  try {
    const body = await request.json();
    valor = String(body && body.stake_usd || '');
  } catch { valor = ''; }
  if (!FORMATO.test(valor) || Number(valor) <= 0) {
    return NextResponse.json({detail:'Formato de valor invalido'},{status:400});
  }
  const base = process.env.OMNIDAYT_DEMO_STOP_URL || 'http://127.0.0.1:8100';
  let parsed;
  try {
    parsed = new URL(base);
  } catch {
    return NextResponse.json({detail:'Ponte dedicada deve ser loopback'},{status:500});
  }
  if (parsed.hostname !== '127.0.0.1' && parsed.hostname !== 'localhost') {
    return NextResponse.json({detail:'Ponte dedicada deve ser loopback'},{status:500});
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 3000);
  try {
    const response = await fetch(`${base}/forex/demo/stake`, {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({stake_usd: valor}),
      cache: 'no-store',
      signal: controller.signal,
    });
    if (!response.ok) throw new Error('unavailable');
    return NextResponse.json(await response.json(), {headers:{'Cache-Control':'no-store'}});
  } catch {
    return NextResponse.json({detail:'Ponte dedicada indisponivel'},{status:503});
  } finally {
    clearTimeout(timer);
  }
}
