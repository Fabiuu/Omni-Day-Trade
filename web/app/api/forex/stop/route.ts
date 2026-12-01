// autenticacao UI->dono pendente; loopback only; nunca chamar /stop legado
import { NextRequest, NextResponse } from 'next/server';
import { requireOwner, csrfFailure } from '../../../../lib/panel-auth';

export const dynamic = 'force-dynamic';
export async function POST(request: NextRequest) {
  const deny = await requireOwner(request);
  if (deny) return deny;
  const csrf = csrfFailure(request);
  if (csrf) return csrf;
  if (process.env.OMNIDAYT_DEMO_STOP_BRIDGE !== '1') {
    return NextResponse.json({detail:'Parada dedicada desabilitada (flag OFF)'},{status:503});
  }
  const base = process.env.OMNIDAYT_DEMO_STOP_URL || 'http://127.0.0.1:8100';
  let parsed;
  try {
    parsed = new URL(base);
  } catch {
    return NextResponse.json({detail:'Ponte STOP dedicada deve ser loopback'},{status:500});
  }
  if (parsed.hostname !== '127.0.0.1' && parsed.hostname !== 'localhost') {
    return NextResponse.json({detail:'Ponte STOP dedicada deve ser loopback'},{status:500});
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 3000);
  try {
    const response = await fetch(`${base}/forex/demo/stop`, {
      method: 'POST',
      cache: 'no-store',
      signal: controller.signal,
    });
    if (!response.ok) {
      // pacote 5: 503 do PARAR TUDO com real_desativado != true = o motor
      // parou mas o REAL NAO foi confirmado desligado; nao e erro de rede.
      let corpo: any = null;
      try { corpo = await response.json(); } catch { corpo = null; }
      if (corpo && typeof corpo === 'object' && 'real_desativado' in corpo && corpo.real_desativado !== true) {
        return NextResponse.json({
          detail: 'REAL não confirmado desligado',
          real_nao_confirmado: true,
          real_desativado: String(corpo.real_desativado).slice(0, 80),
          stop_file_written: corpo.stop_file_written === true,
        }, {status: 503, headers: {'Cache-Control': 'no-store'}});
      }
      throw new Error('unavailable');
    }
    return NextResponse.json(await response.json(), {headers:{'Cache-Control':'no-store'}});
  } catch {
    return NextResponse.json({detail:'Ponte STOP dedicada indisponivel'},{status:503});
  } finally {
    clearTimeout(timer);
  }
}
