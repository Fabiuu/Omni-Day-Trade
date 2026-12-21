// v22x16 : confirmação do link mágico no fluxo PADRÃO do
// Supabase Free. A página /auth/confirm lê o fragment (#access_token)
// e posta aqui. Aceita: access_token (+refresh_token) validado com
// getUser (rede - NUNCA confia no token sem validar), token_hash
// (verifyOtp, idem /api/auth/callback) ou code (exchangeCodeForSession
// PKCE - sem verifier persistido a troca falha e cai no 401). Só o
// e-mail do dono vira sessão (cookie httpOnly, SameSite=Lax, Secure).
// Fail-closed: qualquer falha = 401 sem cookie. CSRF fail-closed
// (commit 11): POST sem sinal de origem do browser = 403.
import { createClient } from '@supabase/supabase-js';
import { NextRequest, NextResponse } from 'next/server';
import { ACCESS_COOKIE, accessMaxAgeSegundos, ownerEmail, REFRESH_COOKIE, csrfFailure } from '../../../../lib/panel-auth';

export const dynamic = 'force-dynamic';

export async function POST(request: NextRequest) {
  const csrf = csrfFailure(request);
  if (csrf) return csrf;
  const url = (process.env.SUPABASE_URL || '').replace(/\/+$/, '');
  const anon = process.env.SUPABASE_ANON_KEY || '';
  const negado = () => NextResponse.json({ detail: 'Link inválido ou expirado' }, { status: 401 });
  if (!url || !anon) return negado();
  let body: Record<string, unknown> = {};
  try {
    body = await request.json();
  } catch {
    return negado();
  }
  // Erro do provedor no fragment/query (error/error_description,
  // ex.: link expirado): nega sem ecoar a descricao e sem cookie.
  if (typeof body?.error === 'string' && body.error
      || typeof body?.error_description === 'string'
      && body.error_description) {
    return negado();
  }
  const sb = createClient(url, anon, { auth: { autoRefreshToken: false, persistSession: false } });
  try {
    let session: { access_token: string; refresh_token?: string | null; expires_at?: number | null; expires_in?: number | null } | null = null;
    let email = '';
    const at = typeof body?.access_token === 'string' ? body.access_token : '';
    const th = typeof body?.token_hash === 'string' ? body.token_hash : '';
    const code = typeof body?.code === 'string' ? body.code : '';
    if (at) {
      const { data, error } = await sb.auth.getUser(at);
      if (error || !data?.user?.email) return negado();
      email = data.user.email;
      session = {
        access_token: at,
        refresh_token: typeof body?.refresh_token === 'string' ? body.refresh_token : undefined,
        // expires_at/expires_in do fragment: so dimensionam o
        // maxAge do cookie (validacao real e o getUser acima).
        expires_at: typeof body?.expires_at === 'number' ? body.expires_at : undefined,
        expires_in: typeof body?.expires_in === 'number' ? body.expires_in : undefined,
      };
    } else if (th) {
      const type = body?.type === 'email' ? 'email' : 'magiclink';
      const { data, error } = await sb.auth.verifyOtp({ token_hash: th, type });
      if (error || !data?.session || !data?.user?.email) return negado();
      email = data.user.email;
      session = data.session;
    } else if (code) {
      const { data, error } = await sb.auth.exchangeCodeForSession(code);
      if (error || !data?.session || !data?.user?.email) return negado();
      email = data.user.email;
      session = data.session;
    } else {
      return negado();
    }
    const dono = ownerEmail();
    if (!dono || email.trim().toLowerCase() !== dono || !session?.access_token) return negado();
    const res = NextResponse.json({ ok: true });
    const opts = { httpOnly: true, secure: true, sameSite: 'lax' as const, path: '/' };
    res.cookies.set(ACCESS_COOKIE, session.access_token, { ...opts, maxAge: accessMaxAgeSegundos(session) });
    if (session.refresh_token) {
      res.cookies.set(REFRESH_COOKIE, session.refresh_token, { ...opts, maxAge: 60 * 60 * 24 * 30 });
    }
    return res;
  } catch {
    return negado();
  }
}
