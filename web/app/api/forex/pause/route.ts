// v22x36d (decisão registrada item 1): PAUSAR/RETOMAR normal do painel local.
// Proxy loopback para a rota dedicada do stop-server (/forex/demo/pause
// e /forex/demo/unpause), que grava/remove PAUSA_NORMAL no work_root.
// NUNCA toca STOP_DONO: parada de emergencia segue em /api/forex/stop.
// autenticacao UI->dono pendente; loopback only.
import { NextRequest, NextResponse } from 'next/server';
import { requireOwner, csrfFailure } from '../../../../lib/panel-auth';

export const dynamic = 'force-dynamic';
export async function POST(request: NextRequest) {
  const deny = await requireOwner(request);
  if (deny) return deny;
  const csrf = csrfFailure(request);
  if (csrf) return csrf;
  if (process.env.OMNIDAYT_DEMO_STOP_BRIDGE !== '1') {
    return NextResponse.json({detail:'Ponte dedicada desabilitada (flag OFF)'},{status:503});
  }
  let acao = 'pause';
  try {
    const body = await request.json();
    if (body && body.acao === 'unpause') acao = 'unpause';
  } catch { acao = 'pause'; }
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
    const response = await fetch(`${base}/forex/demo/${acao}`, {
      method: 'POST',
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
