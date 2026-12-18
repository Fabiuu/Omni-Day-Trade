import { NextRequest, NextResponse } from 'next/server';
import { requireOwner } from '../../../../lib/panel-auth';

const FOREX_PARES = [
  'frxAUDCAD',
  'frxAUDCHF',
  'frxAUDJPY',
  'frxAUDNZD',
  'frxAUDUSD',
  'frxEURAUD',
  'frxEURCAD',
  'frxEURCHF',
  'frxEURGBP',
  'frxEURJPY',
  'frxEURNZD',
  'frxEURUSD',
  'frxGBPAUD',
  'frxGBPCAD',
  'frxGBPCHF',
  'frxGBPJPY',
  'frxGBPNZD',
  'frxGBPUSD',
  'frxNZDJPY',
  'frxNZDUSD',
  'frxUSDCAD',
  'frxUSDCHF',
  'frxUSDJPY',
  'frxUSDMXN',
  'frxUSDPLN',
]; // mesma lista de web/lib/forex-pares.ts (teste compara)
export const dynamic = 'force-dynamic';
export async function GET(request: NextRequest) {
  const deny = await requireOwner(request);
  if (deny) return deny;
  const symbol = request.nextUrl.searchParams.get('symbol') || 'frxEURUSD';
  if (!FOREX_PARES.includes(symbol)) {
    return NextResponse.json({detail:'Ativo inválido'}, {status:422});
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 3000);
  const inicio = Date.now();
  const origem = (tipo: string, codigo: number | null) => ({
    tipo, codigo, latencia_ms: Math.max(0, Date.now() - inicio),
  });
  try {
    const base = process.env.OMNIDAYT_API_URL || 'http://127.0.0.1:8000';
    const response = await fetch(`${base}/forex/status?symbol=${encodeURIComponent(symbol)}`, {
      cache:'no-store', signal:controller.signal,
    });
    if (!response.ok) {
      // #335: origem respondeu, mas nao-2xx nao prova PC offline.
      return NextResponse.json(
        {detail:'Status Forex indisponível', origem:origem('http', response.status)},
        {status:502, headers:{'Cache-Control':'no-store'}});
    }
    let corpo: unknown;
    try { corpo = await response.json(); } catch {
      return NextResponse.json(
        {detail:'Status Forex indisponível', origem:origem('payload_invalido', response.status)},
        {status:502, headers:{'Cache-Control':'no-store'}});
    }
    if (!corpo || typeof corpo !== 'object' || Array.isArray(corpo)) {
      return NextResponse.json(
        {detail:'Status Forex indisponível', origem:origem('payload_invalido', response.status)},
        {status:502, headers:{'Cache-Control':'no-store'}});
    }
    return NextResponse.json(corpo, {headers:{'Cache-Control':'no-store'}});
  } catch (erro) {
    const nome = erro && typeof erro === 'object' && 'name' in erro ? String((erro as {name: unknown}).name) : '';
    if (nome === 'AbortError' || nome === 'TimeoutError' || controller.signal.aborted) {
      return NextResponse.json(
        {detail:'Status Forex indisponível', origem:origem('timeout', null)},
        {status:504, headers:{'Cache-Control':'no-store'}});
    }
    // #323: falha de conexao (sem resposta HTTP) e o unico caso que
    // sustenta pc:offline; timeout/http/payload ficam separados (#335).
    return NextResponse.json(
      {pc:'offline', origem:origem('conexao', null)},
      {status:200, headers:{'Cache-Control':'no-store'}});
  } finally { clearTimeout(timer); }
}
