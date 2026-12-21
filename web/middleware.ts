// v22x31 (decisão registrada): sessão de 30 dias de verdade. O access
// token do Supabase expira em 1h; até aqui o refresh cookie era
// gravado no login mas NUNCA usado (a sessão morria em 1h - o
// "login não fica salvo"). Este middleware roda antes de cada rota:
// access válido (exp > agora + 60s) segue direto; access ausente ou
// vencido com refresh cookie presente chama refreshSession no
// Supabase, confere a allowlist do dono e propaga os tokens novos
// tanto para os guards downstream (request.cookies) quanto para o
// browser (response.cookies).
//
// Correções do link mágico (frentes 5/6):
// - SÓ invalid_grant limpa os cookies (refresh morto de vez). Erro
//   transitório (rede/5xx/rate limit), sessão ausente ou e-mail fora
//   da allowlist NÃO limpam nem propagam: segue sem refresh e os
//   guards continuam fail-closed (getUser válido exigido).
// - Refresh concorrente com o MESMO refresh token é deduplicado
//   (uma chamada em voo por token nesta instância): requests
//   paralelos não queimam o token rotacionado um do outro.
// - maxAge do access vem do expires_at da sessão (accessMaxAgeSegundos),
//   nunca fixo em 1h quando o token vive menos/mais.
// Fail-closed: qualquer erro = sem refresh.
import { createClient } from '@supabase/supabase-js';
import { NextRequest, NextResponse } from 'next/server';
import {
  ACCESS_COOKIE, accessMaxAgeSegundos, ehInvalidGrant, ownerEmail,
  REFRESH_COOKIE,
} from './lib/panel-auth';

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

type ResultadoRefresh = {
  data: {
    user?: { email?: string } | null;
    session?: {
      access_token: string;
      refresh_token?: string | null;
      expires_at?: number | null;
      expires_in?: number | null;
    } | null;
  } | null;
  error: unknown;
};

// Refresh em voo por refresh token (só memória desta instância; o
// token nunca é logado). A entrada morre quando a chamada termina.
const refreshEmVoo = new Map<string, Promise<ResultadoRefresh>>();

function refreshDeduplicado(
  url: string, anon: string, refresh: string,
): Promise<ResultadoRefresh> {
  const emVoo = refreshEmVoo.get(refresh);
  if (emVoo) return emVoo;
  const promessa = (async (): Promise<ResultadoRefresh> => {
    const sb = createClient(url, anon, {
      auth: { autoRefreshToken: false, persistSession: false },
    });
    const { data, error } = await sb.auth.refreshSession(
      { refresh_token: refresh });
    return { data: data as ResultadoRefresh['data'], error };
  })();
  refreshEmVoo.set(refresh, promessa);
  const limpa = () => {
    if (refreshEmVoo.get(refresh) === promessa) {
      refreshEmVoo.delete(refresh);
    }
  };
  promessa.then(limpa, limpa);
  return promessa;
}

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
  let sessao: ResultadoRefresh['data'] = null;
  try {
    const { data, error } = await refreshDeduplicado(url, anon, refresh);
    if (error) {
      if (ehInvalidGrant(error)) {
        // Refresh morto de vez: limpa os cookies e o guard manda
        // para /login. Qualquer outro erro é transitório: mantém.
        const res = NextResponse.next();
        res.cookies.set(ACCESS_COOKIE, '', { ...OPTS, maxAge: 0 });
        res.cookies.set(REFRESH_COOKIE, '', { ...OPTS, maxAge: 0 });
        return res;
      }
      return NextResponse.next();
    }
    const email = data?.user?.email;
    const dono = ownerEmail();
    if (!data?.session?.access_token || !dono
        || (email || '').trim().toLowerCase() !== dono) {
      // Sem sessão utilizável ou fora da allowlist: não propaga e
      // não limpa (só invalid_grant limpa); guards negam.
      return NextResponse.next();
    }
    sessao = data;
  } catch {
    return NextResponse.next();
  }
  const novoAccess = sessao!.session!.access_token;
  const novoRefresh = sessao!.session!.refresh_token || '';
  // Propaga para os guards desta MESMA requisição e para o browser.
  request.cookies.set(ACCESS_COOKIE, novoAccess);
  if (novoRefresh) request.cookies.set(REFRESH_COOKIE, novoRefresh);
  const res = NextResponse.next({ request });
  res.cookies.set(ACCESS_COOKIE, novoAccess, {
    ...OPTS, maxAge: accessMaxAgeSegundos(sessao!.session),
  });
  if (novoRefresh) {
    res.cookies.set(REFRESH_COOKIE, novoRefresh, { ...OPTS, maxAge: 60 * 60 * 24 * 30 });
  }
  return res;
}

export const config = {
  matcher: ['/((?!_next/static|_next/image|favicon.ico|manifest.json|icon-192.png|icon-512.png).*)'],
};
