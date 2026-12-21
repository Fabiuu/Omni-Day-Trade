// v22x4 commit 10: retorno do link mágico. Verifica o token_hash no
// Supabase (verifyOtp), confere a allowlist e grava a sessão em cookie
// httpOnly (SameSite=Lax, Secure). Sem token válido: volta ao login.
// v22x31 (decisão registrada): retorno do Google OAuth (PKCE). O ?code é
// trocado com exchangeCodeForSession usando o code_verifier do cookie
// httpOnly gravado em /api/auth/google; além da allowlist, o e-mail
// precisa constar como verificado (email_confirmed_at ou metadata).
// Fail-closed: qualquer falha = volta ao login sem cookie.
import { createClient } from '@supabase/supabase-js';
import { NextRequest, NextResponse } from 'next/server';
import { ACCESS_COOKIE, accessMaxAgeSegundos, ownerEmail, REFRESH_COOKIE, VERIFIER_COOKIE } from '../../../../lib/panel-auth';

export const dynamic = 'force-dynamic';

export async function GET(request: NextRequest) {
  const url = (process.env.SUPABASE_URL || '').replace(/\/+$/, '');
  const anon = process.env.SUPABASE_ANON_KEY || '';
  const loginUrl = new URL('/login', request.url);
  if (!url || !anon) return NextResponse.redirect(loginUrl);
  // Erro do provedor (error/error_description na query, ex.: link
  // expirado ou consentimento negado): volta ao login sem cookie e
  // sem ecoar a descricao.
  if (request.nextUrl.searchParams.get('error')
      || request.nextUrl.searchParams.get('error_description')) {
    return NextResponse.redirect(loginUrl);
  }
  const code = request.nextUrl.searchParams.get('code') || '';
  if (code) {
    // Fluxo Google (v22x31). O verifier nunca sai do nosso domínio.
    const verifier = request.cookies.get(VERIFIER_COOKIE)?.value || '';
    if (!verifier) return NextResponse.redirect(loginUrl);
    // v22x36: persistSession:true obrigatório - com false o auth-js
    // ignora settings.storage (memory adapter interno) e o exchange
    // nunca lê o verifier. Storage em memória POR REQUISIÇÃO: serve o
    // verifier do cookie VERBATIM (o SDK gravou JSON.stringify na rota
    // google e o getItemAsync faz parse aqui); o _saveSession pós-
    // exchange cai no Map e morre com a request.
    const itens = new Map<string, string>();
    const storage = {
      getItem: (key: string) =>
        (key.endsWith('-code-verifier') && !key.includes('-flow') ? verifier : (itens.get(key) ?? null)),
      setItem: (key: string, value: string) => { itens.set(key, value); },
      removeItem: (key: string) => { itens.delete(key); },
    };
    const sbPkce = createClient(url, anon, {
      auth: { autoRefreshToken: false, persistSession: true, flowType: 'pkce', storage },
    });
    try {
      const { data, error } = await sbPkce.auth.exchangeCodeForSession(code);
      const email = data?.user?.email;
      const verificado = Boolean(
        data?.user?.email_confirmed_at ||
        (data?.user?.user_metadata && (data.user.user_metadata as Record<string, unknown>).email_verified)
      );
      const dono = ownerEmail();
      if (error || !email || !dono || email.trim().toLowerCase() !== dono || !verificado || !data?.session) {
        return NextResponse.redirect(loginUrl);
      }
      const res = NextResponse.redirect(new URL('/', request.url));
      const opts = { httpOnly: true, secure: true, sameSite: 'lax' as const, path: '/' };
      res.cookies.set(ACCESS_COOKIE, data.session.access_token, { ...opts, maxAge: accessMaxAgeSegundos(data.session) });
      if (data.session.refresh_token) {
        res.cookies.set(REFRESH_COOKIE, data.session.refresh_token, { ...opts, maxAge: 60 * 60 * 24 * 30 });
      }
      res.cookies.set(VERIFIER_COOKIE, '', { ...opts, maxAge: 0 });
      return res;
    } catch {
      return NextResponse.redirect(loginUrl);
    }
  }
  const tokenHash = request.nextUrl.searchParams.get('token_hash') || '';
  const type = request.nextUrl.searchParams.get('type') || 'magiclink';
  if (!tokenHash) return NextResponse.redirect(loginUrl);
  const sb = createClient(url, anon, { auth: { autoRefreshToken: false, persistSession: false } });
  try {
    const { data, error } = await sb.auth.verifyOtp({
      token_hash: tokenHash,
      type: type === 'email' ? 'email' : 'magiclink',
    });
    const email = data?.user?.email;
    const dono = ownerEmail();
    if (error || !email || !dono || email.trim().toLowerCase() !== dono || !data?.session) {
      return NextResponse.redirect(loginUrl);
    }
    const res = NextResponse.redirect(new URL('/', request.url));
    const opts = { httpOnly: true, secure: true, sameSite: 'lax' as const, path: '/' };
    res.cookies.set(ACCESS_COOKIE, data.session.access_token, { ...opts, maxAge: accessMaxAgeSegundos(data.session) });
    if (data.session.refresh_token) {
      res.cookies.set(REFRESH_COOKIE, data.session.refresh_token, { ...opts, maxAge: 60 * 60 * 24 * 30 });
    }
    return res;
  } catch {
    return NextResponse.redirect(loginUrl);
  }
}
