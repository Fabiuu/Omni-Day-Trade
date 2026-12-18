// issue 65: limites de perda manuais pela engrenagem LOCAL, sem
// depender do relay. Proxy loopback para a rota dedicada do
// stop-server (/forex/demo/limite), que grava o pendente no
// odt-config.json; o runner (limit_watch) valida e promove ou
// reverte. Mesma fila do comando remoto set_limite_diario/
// set_limite_sessao. NUNCA toca STOP_DONO; loopback only.
import { NextRequest, NextResponse } from 'next/server';
import { requireOwner, csrfFailure } from '../../../../lib/panel-auth';

export const dynamic = 'force-dynamic';
const FORMATO = /^[0-9]{1,6}(\.[0-9]{1,2})?$/;
const KINDS = ['set_limite_diario', 'set_limite_sessao'];

function baseLoopback(): string | null {
  if (process.env.OMNIDAYT_DEMO_STOP_BRIDGE !== '1') return null;
  const base = process.env.OMNIDAYT_DEMO_STOP_URL || 'http://127.0.0.1:8100';
  let parsed;
  try {
    parsed = new URL(base);
  } catch {
    return null;
  }
  if (parsed.hostname !== '127.0.0.1' && parsed.hostname !== 'localhost') {
    return null;
  }
  return base;
}

async function ponte(path: string, init?: RequestInit) {
  const base = baseLoopback();
  if (!base) {
    return NextResponse.json({detail:'Ponte dedicada desabilitada (flag OFF)'},{status:503});
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 3000);
  try {
    const response = await fetch(`${base}${path}`, {
      ...init,
      cache: 'no-store',
      signal: controller.signal,
    });
    const corpo = await response.json().catch(() => ({}));
    return NextResponse.json(corpo, {status: response.status, headers:{'Cache-Control':'no-store'}});
  } catch {
    return NextResponse.json({detail:'Ponte dedicada indisponivel'},{status:503});
  } finally {
    clearTimeout(timer);
  }
}

export async function GET(request: NextRequest) {
  const deny = await requireOwner(request);
  if (deny) return deny;
  return ponte('/forex/demo/limite');
}

export async function POST(request: NextRequest) {
  const deny = await requireOwner(request);
  if (deny) return deny;
  const csrf = csrfFailure(request);
  if (csrf) return csrf;
  let kind = '';
  let valor = '';
  let origem = '';
  try {
    const body = await request.json();
    kind = String(body && body.kind || '');
    valor = String(body && body.valor != null ? body.valor : '');
    origem = String(body && body.origem || '');
  } catch { kind = ''; valor = ''; origem = ''; }
  if (!KINDS.includes(kind) || (valor !== '' && (!FORMATO.test(valor) || Number(valor) <= 0))) {
    return NextResponse.json({detail:'Formato de limite invalido'},{status:400});
  }
  return ponte('/forex/demo/limite', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({kind, valor, origem}),
  });
}
