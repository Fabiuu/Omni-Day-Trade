// v22x4 commit 10: pedido de link mágico. Só envia e-mail se o
// endereço estiver na allowlist (shouldCreateUser=false garante que
// nenhum usuário novo nasce por aqui). Resposta SEMPRE genérica para
// não vazar se um e-mail existe.
import { createClient } from '@supabase/supabase-js';
import { NextRequest, NextResponse } from 'next/server';
import { ownerEmail } from '../../../../lib/panel-auth';

export const dynamic = 'force-dynamic';

export async function POST(request: NextRequest) {
  const url = (process.env.SUPABASE_URL || '').replace(/\/+$/, '');
  const anon = process.env.SUPABASE_ANON_KEY || '';
  if (!url || !anon) {
    return NextResponse.json({ detail: 'Login indisponível (env ausente)' }, { status: 503 });
  }
  let email = '';
  try {
    const body = await request.json();
    email = String(body?.email || '').trim().toLowerCase();
  } catch {
    return NextResponse.json({ detail: 'Pedido inválido' }, { status: 400 });
  }
  const dono = ownerEmail();
  if (dono && email && email.trim().toLowerCase() === dono) {
    const base = (process.env.PANEL_BASE_URL || 'https://seu-painel.vercel.app').replace(/\/+$/, '');
    const sb = createClient(url, anon, { auth: { autoRefreshToken: false, persistSession: false } });
    try {
      await sb.auth.signInWithOtp({
        email,
        // v22x16 : o template padrao do Supabase Free devolve
        // o token no FRAGMENT - o destino precisa ser a pagina client
        // /auth/confirm, que repassa ao POST /api/auth/confirm. O
        // callback token_hash segue para custom SMTP futuro.
        options: { shouldCreateUser: false, emailRedirectTo: `${base}/auth/confirm` },
      });
    } catch {
      // falha de envio não muda a resposta (anti-enumeracao)
    }
  }
  return NextResponse.json({ ok: true, detail: 'Se o e-mail estiver autorizado, o link chega em instantes.' });
}
