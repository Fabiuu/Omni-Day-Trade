import { NextRequest, NextResponse } from 'next/server';
import { requireOwner } from '../../../../lib/panel-auth';

export const dynamic = 'force-dynamic';
// Proxy SOMENTE-LEITURA do modo readonly (Driver 05:12, bloqueio 1):
// no ensaio, TODA consulta do cliente passa por aqui e so vai a API
// do trial via OMNIDAYT_API_URL. Whitelist fechada de GETs do painel;
// qualquer outro caminho = 404, qualquer outro metodo = 405. Nenhum
// controle geral (start/stop) e proxy algum de escrita existe aqui.
const PERMITIDOS = new Set([
  'status', 'live', 'scoreboard', 'curve', 'preview-meta',
  'shadow/structure', 'shadow/confidence', 'shadow/validation',
]);

export async function GET(request: NextRequest) {
  // commit 11 : guarda de dono ANTES do proxy - sem sessao,
  // 401 sem proxyar nada (o caminho nem e avaliado).
  const deny = await requireOwner(request);
  if (deny) return deny;
  const trecho = request.nextUrl.pathname.replace(/^\/api\/painel\//, '');
  if (!PERMITIDOS.has(trecho)) {
    return NextResponse.json({ detail: 'Caminho não disponível no modo somente leitura' }, { status: 404 });
  }
  const base = process.env.OMNIDAYT_API_URL || 'http://127.0.0.1:8000';
  const alvo = trecho.startsWith('shadow/') ? '/api/' + trecho : '/' + trecho;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 3000);
  try {
    const response = await fetch(`${base}${alvo}${request.nextUrl.search}`, {
      cache: 'no-store', signal: controller.signal,
    });
    if (!response.ok) throw new Error('unavailable');
    return NextResponse.json(await response.json(), { headers: { 'Cache-Control': 'no-store' } });
  } catch {
    return NextResponse.json({ detail: 'API do ensaio indisponível' }, { status: 503 });
  } finally { clearTimeout(timer); }
}

export async function POST(request: NextRequest) {
  const deny = await requireOwner(request);
  if (deny) return deny;
  return NextResponse.json({ detail: 'Modo somente leitura' }, { status: 405 });
}
