// v22x28 (escopo UI v7, decisão registrada item 2): candles M15 REAIS do
// state.json do LAUNCHER (runner intocado). Default OFF: sem
// OMNIDAYT_STATE_JSON a rota responde 503 e a UI rotula "sem dado".
// Frescor 90s (mesma regra do relay): velho = stale, nunca atual.
// Nenhum candle e sintetizado; erro nao revela caminho.
import { NextRequest, NextResponse } from 'next/server';
import { FOREX_PARES } from '../../../../lib/forex-pares';
import { requireOwner } from '../../../../lib/panel-auth';
import { heartbeatVivo } from '../../../../lib/frescor-painel';
import { readFile } from 'fs/promises';

export const dynamic = 'force-dynamic';

const SYMBOLS = FOREX_PARES;

function candleOk(c: unknown): boolean {
  return Array.isArray(c) && c.length === 5
    && c.every((v) => typeof v === 'number' && Number.isFinite(v));
}

export async function GET(request: NextRequest) {
  const deny = await requireOwner(request);
  if (deny) return deny;
  const symbol = request.nextUrl.searchParams.get('symbol') || 'frxEURUSD';
  if (!SYMBOLS.includes(symbol)) {
    return NextResponse.json({ detail: 'Ativo inválido' }, { status: 422 });
  }
  const path = process.env.OMNIDAYT_STATE_JSON || '';
  if (!path) {
    return NextResponse.json(
      { detail: 'Candles locais desabilitados (env ausente)' }, { status: 503 });
  }
  try {
    const raw = JSON.parse(await readFile(path, 'utf8'));
    const ts = typeof raw?.ts_epoch === 'number' && Number.isFinite(raw.ts_epoch)
      ? raw.ts_epoch : 0;
    const age = Math.max(0, Math.floor(Date.now() / 1000 - ts));
    const lista = raw?.candles?.[symbol];
    const candles = (Array.isArray(lista) ? lista.filter(candleOk) : []).slice(-60);
    const sd = raw?.stats_dia;
    const inteiroNaoNegativo = (v: unknown) => typeof v === 'number' && Number.isInteger(v) && v >= 0 ? v : undefined;
    const stats = sd && typeof sd === 'object' ? {
      resultado_dia: typeof sd.resultado_dia === 'number' && Number.isFinite(sd.resultado_dia) ? sd.resultado_dia : null,
      trades_dia: typeof sd.trades_dia === 'number' && Number.isFinite(sd.trades_dia) ? sd.trades_dia : null,
      limite_diario: null,
      parada_automatica: null,
      // Placar dia/total (paridade com painel_estatico.py): sem
      // repassar wins/losses o painel local ficava em 'sem dado'.
      wins_dia: inteiroNaoNegativo(sd.wins_dia),
      losses_dia: inteiroNaoNegativo(sd.losses_dia),
      wins_total: inteiroNaoNegativo(sd.wins_total),
      losses_total: inteiroNaoNegativo(sd.losses_total),
    } : null;
    return NextResponse.json({
      schema_version: 1, symbol, granularity_s: 900, candles,
      stats_dia: stats,
      saldo_demo: typeof raw?.saldo_demo === 'number' && Number.isFinite(raw.saldo_demo) ? raw.saldo_demo : null,
      saldo_demo_ts: typeof raw?.saldo_demo_ts === 'number' && Number.isFinite(raw.saldo_demo_ts) ? raw.saldo_demo_ts : null,
      // ts no futuro alem do skew nao e observed (idade zerada escondia
      // state corrompido como vivo para sempre); limite 91 = age <= 90.
      age_s: age, status: heartbeatVivo(ts, Date.now() / 1000, 91) ? 'observed' : 'stale',
    }, { headers: { 'Cache-Control': 'no-store' } });
  } catch {
    return NextResponse.json({ detail: 'State local indisponível' }, { status: 503 });
  }
}
