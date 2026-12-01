// v22x31 (decisão registrada): início do login "Entrar com Google".
// PKCE server-side: signInWithOAuth gera o code_verifier e o guarda
// via storage adapter - capturamos o verifier em cookie httpOnly de
// 10 min (sobrevive ao roundtrip para o Google no MESMO contexto, e
// nunca sai do nosso domínio). O usuário é redirecionado ao Google;
// o retorno entra em /api/auth/callback?code=..., que troca o code
// com o verifier do cookie. Navegação in-window: no PWA/atalho do
// iPhone o Google abre na visualização in-app e o retorno para um
// path in-scope volta ao web app, então a sessão fica no jar do app.
import { createClient } from '@supabase/supabase-js';
import { NextRequest, NextResponse } from 'next/server';
import { VERIFIER_COOKIE } from '../../../../lib/panel-auth';

export const dynamic = 'force-dynamic';

export async function GET(request: NextRequest) {
  const url = (process.env.SUPABASE_URL || '').replace(/\/+$/, '');
  const anon = process.env.SUPABASE_ANON_KEY || '';
  const loginUrl = new URL('/login', request.url);
  if (!url || !anon) return NextResponse.redirect(loginUrl);
  const base = (process.env.PANEL_BASE_URL || 'https://seu-painel.vercel.app').replace(/\/+$/, '');
  // v22x36 (bug do deploy Vercel: 307 /login sem cookie PKCE): com
  // persistSession:false o auth-js IGNORA settings.storage e usa um
  // memory adapter interno (GoTrueClient, bloco persistSession), então
  // o storage custom nunca recebia setItem e o verifier ficava vazio.
  // Fix: persistSession:true com storage em memória ESTRITAMENTE por
  // requisição (Map criado aqui; nada cruza requests nem sai do
  // processo). O SDK grava 3 chaves (slot por flow, índice e a chave
  // legada `<storageKey>-code-verifier`, escrita por último); capturamos
  // a legada, excluindo as que contêm '-flow'. O valor vai VERBATIM
  // (o SDK grava JSON.stringify) para o cookie, e o callback devolve
  // verbatim: o getItemAsync do SDK faz o JSON.parse no retorno.
  const itens = new Map<string, string>();
  const storage = {
    getItem: (key: string) => itens.get(key) ?? null,
    setItem: (key: string, value: string) => { itens.set(key, value); },
    removeItem: (key: string) => { itens.delete(key); },
  };
  const sb = createClient(url, anon, {
    auth: {
      autoRefreshToken: false,
      persistSession: true,
      flowType: 'pkce',
      storage,
    },
  });
  try {
    const { data, error } = await sb.auth.signInWithOAuth({
      provider: 'google',
      options: {
        redirectTo: `${base}/api/auth/callback`,
        skipBrowserRedirect: true,
      },
    });
    const verifier =
      // Array.from (nao spread): o tsconfig da Vercel tem target baixo
      // sem downlevelIteration e o spread de Map quebra o build (14:16).
      Array.from(itens.entries()).filter(([k]) => k.endsWith('-code-verifier') && !k.includes('-flow')).pop()?.[1] || '';
    if (error || !data?.url || !verifier) return NextResponse.redirect(loginUrl);
    const res = NextResponse.redirect(data.url);
    res.cookies.set(VERIFIER_COOKIE, verifier, {
      httpOnly: true,
      secure: true,
      sameSite: 'lax',
      path: '/',
      maxAge: 600,
    });
    return res;
  } catch {
    return NextResponse.redirect(loginUrl);
  }
}
