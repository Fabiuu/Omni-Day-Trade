// v22x31 (decisão registrada): sessão de 30 dias de verdade. O access
// token do Supabase expira em 1h; até aqui o refresh cookie era
// gravado no login mas NUNCA usado (a sessão morria em 1h - o
// "login não fica salvo"). Este middleware roda antes de cada rota:
// access válido (exp > agora + 60s) segue direto; access ausente ou
// vencido com refresh cookie presente chama refreshSession no
// Supabase, confere a allowlist do dono e propaga os tokens novos
// tanto para os guards downstream (request.cookies) quanto para o
// browser (response.cookies). Refresh inválido/expirado limpa os
// cookies e o guard manda para /login. Fail-closed: qualquer erro =
// sem refresh (guards continuam exigindo getUser válido).
import { createClient } from '@supabase/supabase-js';
import { NextRequest, NextResponse } from 'next/server';
import { ACCESS_COOKIE, ownerEmail, REFRESH_COOKIE } from './lib/panel-auth';

// Exp do JWT (sem verificar assinatura - a verificação real continua
// sendo o getUser server-side nos guards; aqui é só para decidir se
// vale chamar o refresh). Retorna 0 se ilegível.
function jwtExpSegundos(token: string): number {
  try {
    const parte = token.split('.')[1] || '';
    const b64 = parte.replace(/-/g, '+').replace(/_/g, '/');
    const json = JSON.parse(atob(b64));
    return typeof json.exp === 'number' ? json.exp : 0;
  } catch {
    return 0;
  }
}

const OPTS = { httpOnly: true, secure: true, sameSite: 'lax' as const, path: '/' };

export async function middleware(request: NextRequest) {
  const url = (process.env.SUPABASE_URL || '').replace(/\/+$/, '');
  const anon = process.env.SUPABASE_ANON_KEY || '';
  if (!url || !anon) return NextResponse.next();
  const access = request.cookies.get(ACCESS_COOKIE)?.value || '';
  if (access && jwtExpSegundos(access) > Date.now() / 1000 + 60) {
    return NextResponse.next();
  }
  const refresh = request.cookies.get(REFRESH_COOKIE)?.value || '';
  if (!refresh) return NextResponse.next();
  const sb = createClient(url, anon, {
    auth: { autoRefreshToken: false, persistSession: false },
  });
  let novoAccess = '';
  let novoRefresh = '';
  try {
    const { data, error } = await sb.auth.refreshSession({ refresh_token: refresh });
    const email = data?.user?.email;
    const dono = ownerEmail();
    if (error || !data?.session || !dono || (email || '').trim().toLowerCase() !== dono) {
      // Refresh inválido/expirado ou não é o dono: limpa os cookies.
      const res = NextResponse.next();
      res.cookies.set(ACCESS_COOKIE, '', { ...OPTS, maxAge: 0 });
      res.cookies.set(REFRESH_COOKIE, '', { ...OPTS, maxAge: 0 });
      return res;
    }
    novoAccess = data.session.access_token;
    novoRefresh = data.session.refresh_token || '';
  } catch {
    return NextResponse.next();
  }
  // Propaga para os guards desta MESMA requisição e para o browser.
  request.cookies.set(ACCESS_COOKIE, novoAccess);
  if (novoRefresh) request.cookies.set(REFRESH_COOKIE, novoRefresh);
  const res = NextResponse.next({ request });
  res.cookies.set(ACCESS_COOKIE, novoAccess, { ...OPTS, maxAge: 60 * 60 });
  if (novoRefresh) {
    res.cookies.set(REFRESH_COOKIE, novoRefresh, { ...OPTS, maxAge: 60 * 60 * 24 * 30 });
  }
  return res;
}

export const config = {
  matcher: ['/((?!_next/static|_next/image|favicon.ico|manifest.json|icon-192.png|icon-512.png).*)'],
};
