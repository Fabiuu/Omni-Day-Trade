import { NextRequest, NextResponse } from 'next/server';
import { requireOwner } from '../../../../lib/panel-auth';

// v22x12 (decisão registrada): proxy read-only do runner CONTINUO
// (cycle-log real). Mesma whitelist/codigos de /api/forex/status;
// a API nativa expoe /continuo/status (v22x11).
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
  const symbol = request.nextUrl.searchParams.get('symbol');
  if (symbol && !FOREX_PARES.includes(symbol)) {
    return NextResponse.json({detail:'Ativo inválido'}, {status:422});
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 3000);
  try {
    const base = process.env.OMNIDAYT_API_URL || 'http://127.0.0.1:8000';
    const response = await fetch(`${base}/continuo/status${symbol ? `?symbol=${encodeURIComponent(symbol)}` : ''}`, {
      cache:'no-store', signal:controller.signal,
    });
    if (!response.ok) throw new Error('unavailable');
    return NextResponse.json(await response.json(), {headers:{'Cache-Control':'no-store'}});
  } catch {
    return NextResponse.json({detail:'Status do contínuo indisponível'}, {status:503});
  } finally { clearTimeout(timer); }
}
