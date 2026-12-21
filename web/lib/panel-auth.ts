// v22x4 commit 10 (02:43-02:44): autenticação do dono no painel.
// Login por link mágico do Supabase Auth (projeto omni-day-trade-relay);
// a sessão (access_token do Supabase) vai em cookie httpOnly e é
// validada SERVER-SIDE em TODA rota via auth.getUser + allowlist de
// e-mail. Fail-closed: qualquer falha = sem sessão = 401/redirect.
import { createClient, SupabaseClient } from '@supabase/supabase-js';
import { NextRequest, NextResponse } from 'next/server';

// E-mail autorizado configurado pelo ambiente; vazio mantém o acesso fechado.
export function ownerEmail(): string | null {
  const v = (process.env.PANEL_OWNER_EMAIL || '').trim().toLowerCase();
  return v === '' ? null : v;
}
// maxAge do cookie de access a partir do expires_at da sessao
// (epoch em segundos, como o Supabase devolve): o cookie morre junto
// com o token, nunca depois. Sem expires_at legivel, tenta o exp do
// JWT; sem nenhum dos dois, 1h (padrao historico). expires_at no
// passado = 0 (cookie nasce morto, fail-closed).
export function accessMaxAgeSegundos(
  session: { access_token?: string; expires_at?: unknown; expires_in?: unknown } | null | undefined,
  agoraSeg: number = Date.now() / 1000,
): number {
  const exp = session?.expires_at;
  if (typeof exp === 'number' && Number.isFinite(exp) && exp > 0) {
    return Math.max(0, Math.floor(exp - agoraSeg));
  }
  const token = session?.access_token || '';
  try {
    const parte = token.split('.')[1] || '';
    const json = JSON.parse(atob(parte.replace(/-/g, '+').replace(/_/g, '/')));
    if (typeof json.exp === 'number' && json.exp > 0) {
      return Math.max(0, Math.floor(json.exp - agoraSeg));
    }
  } catch { /* token ilegivel: cai no padrao abaixo */ }
  const dentro = session?.expires_in;
  if (typeof dentro === 'number' && Number.isFinite(dentro) && dentro > 0) {
    return Math.floor(dentro);
  }
  return 60 * 60;
}

// So invalid_grant prova que o refresh token morreu de vez (revogado/
// expirado no servidor de auth). Erro transitorio (rede, 5xx, rate
// limit) NAO pode limpar os cookies: a sessao de 30d sobrevive a uma
// falha passageira e o proximo request tenta de novo.
export function ehInvalidGrant(error: unknown): boolean {
  if (!error || typeof error !== 'object') return false;
  const e = error as Record<string, unknown>;
  if (e.code === 'invalid_grant' || e.error === 'invalid_grant') return true;
  const msg = typeof e.message === 'string' ? e.message : '';
  return msg.includes('invalid_grant');
}

export const ACCESS_COOKIE = 'odt_sb_access';
export const REFRESH_COOKIE = 'odt_sb_refresh';
// v22x31: code_verifier do PKCE (login Google), cookie de 10 min.
export const VERIFIER_COOKIE = 'odt_sb_pkce';

let _client: SupabaseClient | null = null;
function supabase(): SupabaseClient | null {
  const url = (process.env.SUPABASE_URL || '').replace(/\/+$/, '');
  const anon = process.env.SUPABASE_ANON_KEY || '';
  if (!url || !anon) return null;
  if (!_client) {
    _client = createClient(url, anon, {
      auth: { autoRefreshToken: false, persistSession: false },
    });
  }
  return _client;
}

export interface OwnerSession { email: string; }

// Valida a sessão do cookie contra o Supabase (chamada de rede) e a
// allowlist. Retorna null para qualquer falha (fail-closed).
export async function getOwnerSession(request: NextRequest): Promise<OwnerSession | null> {
  const sb = supabase();
  if (!sb) return null;
  const access = request.cookies.get(ACCESS_COOKIE)?.value || '';
  if (!access) return null;
  try {
    const { data, error } = await sb.auth.getUser(access);
    if (error || !data?.user?.email) return null;
    const dono = ownerEmail();
    if (!dono) return null;
    if (data.user.email.trim().toLowerCase() !== dono) return null;
    return { email: data.user.email };
  } catch {
    return null;
  }
}

// Mesma validação a partir do cookie store do Next (Server
// Components/Route Handlers sem NextRequest). Fail-closed idem.
export async function getOwnerSessionFromCookies(store: { get(name: string): { value: string } | undefined }): Promise<OwnerSession | null> {
  const sb = supabase();
  if (!sb) return null;
  const access = store.get(ACCESS_COOKIE)?.value || '';
  if (!access) return null;
  try {
    const { data, error } = await sb.auth.getUser(access);
    if (error || !data?.user?.email) return null;
    const dono = ownerEmail();
    if (!dono) return null;
    if (data.user.email.trim().toLowerCase() !== dono) return null;
    return { email: data.user.email };
  } catch {
    return null;
  }
}

export function unauthorized(): NextResponse {
  return NextResponse.json({ detail: 'Autenticação necessária' }, { status: 401 });
}

// Guard para route handlers de LEITURA/COMANDO: null = segue, senão
// responda o NextResponse retornado (401 sem dado algum).
export async function requireOwner(request: NextRequest): Promise<NextResponse | null> {
  const session = await getOwnerSession(request);
  if (!session) return unauthorized();
  return null;
}

// CSRF/origem para rotas de COMANDO (POST): cookie SameSite=Lax já
// barra POST cross-site; aqui exigimos também Origin/Referer do mesmo
// host quando o header vier (browser sempre manda em fetch same-origin
// POST? não: Origin só em CORS/POST — verificamos quando presente e
// exigimos Sec-Fetch-Site same-origin quando presente).
export function csrfFailure(request: NextRequest): NextResponse | null {
  // commit 11 : FAIL-CLOSED - rota de comando POST exige
  // sinal de origem do browser. Origin/Referer de outro host = 403;
  // Sec-Fetch-Site cross-site = 403; SEM NENHUM dos tres headers
  // (cliente nao-browser ou stripper) = 403. O browser sempre manda
  // Origin em POST e Sec-Fetch-Site em qualquer fetch, entao o
  // painel real nao e afetado.
  const host = request.headers.get('host') || '';
  const origin = request.headers.get('origin');
  const referer = request.headers.get('referer');
  const sfs = request.headers.get('sec-fetch-site');
  if (!origin && !referer && !sfs) {
    return NextResponse.json({ detail: 'Origem inválida' }, { status: 403 });
  }
  for (const fonte of [origin, referer]) {
    if (fonte) {
      try {
        if (new URL(fonte).host !== host) {
          return NextResponse.json({ detail: 'Origem inválida' }, { status: 403 });
        }
      } catch {
        return NextResponse.json({ detail: 'Origem inválida' }, { status: 403 });
      }
    }
  }
  if (sfs && sfs !== 'same-origin' && sfs !== 'same-site' && sfs !== 'none') {
    return NextResponse.json({ detail: 'Origem inválida' }, { status: 403 });
  }
  return null;
}
