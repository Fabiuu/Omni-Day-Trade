import { NextRequest, NextResponse } from 'next/server';
import { requireOwner } from '../../../../lib/panel-auth';

export const dynamic = 'force-dynamic';
// Modo de EXECUCAO (flag), nao remocao de feature (decisão registrada):
// o painel final mantem start/stop e o botao REAL; no ensaio o
// launcher sobe com OMNIDAYT_PAINEL_READONLY=1 e os controles gerais
// ficam desabilitados + todas as consultas passam pelo proxy local.
// commit 11 : guarda de dono tambem na rota de modo - sem
// sessao, 401 sem vazar nem o flag readonly.
export async function GET(request: NextRequest) {
  const deny = await requireOwner(request);
  if (deny) return deny;
  return NextResponse.json(
    { readonly: process.env.OMNIDAYT_PAINEL_READONLY === '1' },
    { headers: { 'Cache-Control': 'no-store' } });
}
