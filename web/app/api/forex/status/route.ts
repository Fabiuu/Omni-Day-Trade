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
  try {
    const base = process.env.OMNIDAYT_API_URL || 'http://127.0.0.1:8000';
    const response = await fetch(`${base}/forex/status?symbol=${encodeURIComponent(symbol)}`, {
      cache:'no-store', signal:controller.signal,
    });
    if (!response.ok) throw new Error('unavailable');
    return NextResponse.json(await response.json(), {headers:{'Cache-Control':'no-store'}});
  } catch {
    // #323: PC/relay inalcançável não é erro do painel — o painel já
    // mostra "SEM CONEXÃO COM O PC" lendo o relay e trata corpo sem
    // schema_version como sem dado. Devolver 200 {pc:'offline'} em
    // vez de 503 evita registrar erro falso; o caso online não muda.
    return NextResponse.json({pc:'offline'}, {status:200});
  } finally { clearTimeout(timer); }
}
