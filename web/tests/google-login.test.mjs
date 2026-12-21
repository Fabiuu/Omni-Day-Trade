// Testes do login Google (v22x31, o dono): rota de início
// /api/auth/google (PKCE + cookie verifier), branch ?code do
// /api/auth/callback (allowlist + e-mail verificado + cookies) e o
// middleware de sessão 30d (refresh quando o access vence).
// Como rodar: cd web && npm ci && npx tsc middleware.ts \
//   lib/panel-auth.ts app/api/auth/google/route.ts \
//   app/api/auth/callback/route.ts --outDir \
//   /tmp/v22x31-auth-build --module commonjs --target es2022 \
//   --skipLibCheck && node --test tests/google-login.test.mjs
// Stubba 'next/server' e '@supabase/supabase-js'; nenhum serviço real
// é chamado. SUPABASE_URL/SUPABASE_ANON_KEY são ligados por teste.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require2 = createRequire(import.meta.url);
const Module = require2('module');

function makeJar(initial = {}) {
  const map = new Map(Object.entries(initial));
  return {
    map,
    jar: [],
    get(n) { const v = map.get(n); return v === undefined ? undefined : { value: v }; },
    set(n, v, o) { map.set(n, v); this.jar.push([n, v, o]); },
  };
}

const NextResponseStub = {
  json(body, init) {
    return {
      status: (init && init.status) ?? 200, body,
      cookies: makeJar(),
    };
  },
  redirect(url) {
    return { status: 307, location: String(url), cookies: makeJar() };
  },
  next(init) {
    return { status: 200, request: init && init.request, cookies: makeJar() };
  },
};

// Comportamento do cliente Supabase ajustável por teste.
let supaAuth = {};
let clientesCriados = [];

const origRequire = Module.prototype.require;
Module.prototype.require = function (id) {
  if (id === 'next/server') return { NextResponse: NextResponseStub };
  if (id === '@supabase/supabase-js') {
    return {
      createClient: (url, anon, opts) => {
        const c = { auth: supaAuth, _opts: opts };
        clientesCriados.push(c);
        return c;
      },
    };
  }
  return origRequire.apply(this, arguments);
};
const google = require2('/tmp/v22x31-auth-build/app/api/auth/google/route.js');
const callback = require2('/tmp/v22x31-auth-build/app/api/auth/callback/route.js');
const mw = require2('/tmp/v22x31-auth-build/middleware.js');
Module.prototype.require = origRequire;

function resetEnv() {
  process.env.SUPABASE_URL = 'https://proj.supabase.co';
  process.env.SUPABASE_ANON_KEY = 'anon-teste';
  delete process.env.PANEL_BASE_URL;
  process.env.PANEL_OWNER_EMAIL = 'dono@exemplo.com'; // v22x37d: dono vem do ambiente (16:28:31)
}
function resetClientes() { clientesCriados = []; }

function reqGoogle() {
  return { url: 'https://painel/api/auth/google', cookies: makeJar(), nextUrl: { searchParams: { get: () => null } } };
}
function reqCallback(params, cookies = {}) {
  return {
    url: 'https://painel/api/auth/callback',
    cookies: makeJar(cookies),
    nextUrl: { searchParams: { get: (k) => params[k] ?? null } },
  };
}
function reqMiddleware(cookies = {}) {
  return { url: 'https://painel/', cookies: makeJar(cookies), headers: { get: () => null } };
}

function jwtComExp(exp) {
  const payload = Buffer.from(JSON.stringify({ exp })).toString('base64url');
  return `h.${payload}.s`;
}

const OWNER = 'dono@exemplo.com';
const SESSAO = { access_token: jwtComExp(Math.floor(Date.now() / 1000) + 3600), refresh_token: 'rt-novo' };

test('google: redireciona ao provider e grava verifier em cookie httpOnly de 10 min', async () => {
  resetEnv(); resetClientes();
  supaAuth = {
    signInWithOAuth: async ({ provider, options }) => {
      assert.equal(provider, 'google');
      // Preview login (PR auth-base-url): a base vem da origem da
      // requisição, não do placeholder fixo — o request é https://painel,
      // então o redirectTo é https://painel/... (PANEL_BASE_URL é só
      // fallback quando a origem não dá pra derivar).
      assert.equal(options.redirectTo, 'https://painel/api/auth/callback');
      // o supabase-js grava o verifier via storage antes de retornar
      clientesCriados[0]._opts.auth.storage.setItem('sb-proj-auth-token-code-verifier', 'verifier-abc');
      return { data: { url: 'https://accounts.google.com/o/oauth2/auth?x=1' }, error: null };
    },
  };
  const res = await google.GET(reqGoogle());
  assert.equal(res.status, 307);
  assert.match(res.location, /^https:\/\/accounts\.google\.com\//);
  const gravados = clientesCriados[0]._opts.auth;
  assert.equal(gravados.flowType, 'pkce');
  // v22x36 (regra aprovada: persistSession:true
  // com storage server-side por requisição): com false o auth-js real
  // ignora o storage custom e o verifier ficava vazio (bug do deploy).
  assert.equal(gravados.persistSession, true);
  const [nome, valor, opts] = res.cookies.jar.find((j) => j[0] === 'odt_sb_pkce');
  assert.equal(valor, 'verifier-abc');
  assert.equal(opts.httpOnly, true);
  assert.equal(opts.maxAge, 600);
});

test('google: storage adapter captura o verifier gravado pelo signInWithOAuth', async () => {
  resetEnv(); resetClientes();
  supaAuth = {
    signInWithOAuth: async () => {
      // simula o supabase-js gravando o verifier via storage
      const st = clientesCriados[0]._opts.auth.storage;
      st.setItem('sb-proj-auth-token-code-verifier', 'verifier-123');
      return { data: { url: 'https://accounts.google.com/x' }, error: null };
    },
  };
  const res = await google.GET(reqGoogle());
  assert.equal(res.status, 307);
  const [nome, valor, opts] = res.cookies.jar.find((j) => j[0] === 'odt_sb_pkce');
  assert.equal(valor, 'verifier-123');
  assert.equal(opts.httpOnly, true);
  assert.equal(opts.maxAge, 600);
});

test('google: sem URL do provider volta ao login sem cookie', async () => {
  resetEnv(); resetClientes();
  supaAuth = { signInWithOAuth: async () => ({ data: {}, error: new Error('falha') }) };
  const res = await google.GET(reqGoogle());
  assert.match(res.location, /\/login$/);
  assert.equal(res.cookies.jar.length, 0);
});

test('callback code: dono com e-mail verificado recebe sessão 1h+30d e verifier limpo', async () => {
  resetEnv(); resetClientes();
  supaAuth = {
    exchangeCodeForSession: async (code) => {
      assert.equal(code, 'code-ok');
      const st = clientesCriados[0]._opts.auth.storage;
      assert.equal(st.getItem('sb-proj-auth-token-code-verifier'), 'verifier-123');
      return {
        data: {
          user: { email: OWNER, email_confirmed_at: '2026-11-23T00:00:00Z', user_metadata: {} },
          session: { access_token: 'at-1', refresh_token: 'rt-1' },
        },
        error: null,
      };
    },
  };
  const res = await callback.GET(reqCallback({ code: 'code-ok' }, { odt_sb_pkce: 'verifier-123' }));
  assert.equal(res.status, 307);
  assert.match(res.location, /https:\/\/painel\/$/);
  const jar = new Map(res.cookies.jar.map((j) => [j[0], j]));
  assert.equal(jar.get('odt_sb_access')[1], 'at-1');
  assert.equal(jar.get('odt_sb_access')[2].maxAge, 3600);
  assert.equal(jar.get('odt_sb_refresh')[2].maxAge, 30 * 24 * 3600);
  assert.equal(jar.get('odt_sb_pkce')[2].maxAge, 0);
});

test('callback code: outro e-mail do Google não vira sessão', async () => {
  resetEnv(); resetClientes();
  supaAuth = {
    exchangeCodeForSession: async () => ({
      data: {
        user: { email: 'intruso@example.com', email_confirmed_at: '2026-01-01T00:00:00Z', user_metadata: {} },
        session: { access_token: 'at-x', refresh_token: 'rt-x' },
      },
      error: null,
    }),
  };
  const res = await callback.GET(reqCallback({ code: 'c' }, { odt_sb_pkce: 'v' }));
  assert.match(res.location, /\/login$/);
  assert.equal(res.cookies.jar.length, 0);
});

test('callback code: e-mail do dono NÃO verificado não vira sessão', async () => {
  resetEnv(); resetClientes();
  supaAuth = {
    exchangeCodeForSession: async () => ({
      data: {
        user: { email: OWNER, email_confirmed_at: null, user_metadata: {} },
        session: { access_token: 'at-x', refresh_token: 'rt-x' },
      },
      error: null,
    }),
  };
  const res = await callback.GET(reqCallback({ code: 'c' }, { odt_sb_pkce: 'v' }));
  assert.match(res.location, /\/login$/);
  assert.equal(res.cookies.jar.length, 0);
});

test('callback code: sem verifier no cookie volta ao login sem chamar o Supabase', async () => {
  resetEnv(); resetClientes();
  supaAuth = {
    exchangeCodeForSession: async () => { throw new Error('não devia chamar'); },
  };
  const res = await callback.GET(reqCallback({ code: 'c' }, {}));
  assert.match(res.location, /\/login$/);
});

test('middleware: access válido segue sem chamar refresh', async () => {
  resetEnv(); resetClientes();
  supaAuth = { refreshSession: async () => { throw new Error('não devia chamar'); } };
  const req = reqMiddleware({ odt_sb_access: jwtComExp(Math.floor(Date.now() / 1000) + 600) });
  const res = await mw.middleware(req);
  assert.equal(res.status, 200);
  assert.equal(res.cookies.jar.length, 0);
});

test('middleware: access vencido + refresh válido renova e propaga expires_at+30d', async () => {
  resetEnv(); resetClientes();
  let chamou = 0;
  supaAuth = {
    refreshSession: async ({ refresh_token }) => {
      chamou++;
      assert.equal(refresh_token, 'rt-velho');
      return { data: { user: { email: OWNER }, session: SESSAO }, error: null };
    },
  };
  const req = reqMiddleware({
    odt_sb_access: jwtComExp(Math.floor(Date.now() / 1000) - 10),
    odt_sb_refresh: 'rt-velho',
  });
  const res = await mw.middleware(req);
  assert.equal(chamou, 1);
  // guards downstream veem o token novo na MESMA requisição
  assert.equal(req.cookies.get('odt_sb_access').value, SESSAO.access_token);
  assert.equal(req.cookies.get('odt_sb_refresh').value, 'rt-novo');
  const jar = new Map(res.cookies.jar.map((j) => [j[0], j]));
  assert.equal(jar.get('odt_sb_access')[1], SESSAO.access_token);
  // maxAge vem do exp/expires_at da sessão (~3600s), não fixo.
  assert.ok(jar.get('odt_sb_access')[2].maxAge >= 3598
    && jar.get('odt_sb_access')[2].maxAge <= 3600);
  assert.equal(jar.get('odt_sb_refresh')[2].maxAge, 30 * 24 * 3600);
});

test('middleware: refresh de outro e-mail não propaga nem limpa', async () => {
  resetEnv(); resetClientes();
  supaAuth = {
    refreshSession: async () => ({
      data: { user: { email: 'intruso@example.com' }, session: SESSAO },
      error: null,
    }),
  };
  const req = reqMiddleware({ odt_sb_refresh: 'rt-qualquer' });
  const res = await mw.middleware(req);
  // Só invalid_grant limpa: fora da allowlist não propaga (guard
  // nega) e não apaga cookie nenhum.
  assert.equal(res.cookies.jar.length, 0);
  assert.equal(req.cookies.get('odt_sb_access'), undefined);
});

test('middleware: refresh invalid_grant limpa os cookies', async () => {
  resetEnv(); resetClientes();
  const erro = new Error('invalid_grant: refresh token revogado');
  erro.code = 'invalid_grant';
  supaAuth = { refreshSession: async () => ({ data: {}, error: erro }) };
  const req = reqMiddleware({ odt_sb_refresh: 'rt-morto' });
  const res = await mw.middleware(req);
  const jar = new Map(res.cookies.jar.map((j) => [j[0], j]));
  assert.equal(jar.get('odt_sb_access')[2].maxAge, 0);
  assert.equal(jar.get('odt_sb_refresh')[2].maxAge, 0);
});

test('middleware: erro transitório de refresh mantém os cookies', async () => {
  resetEnv(); resetClientes();
  supaAuth = {
    refreshSession: async () => ({
      data: {}, error: new Error('fetch failed: rede caiu'),
    }),
  };
  const req = reqMiddleware({ odt_sb_refresh: 'rt-vivo' });
  const res = await mw.middleware(req);
  assert.equal(res.status, 200);
  assert.equal(res.cookies.jar.length, 0);
});

test('middleware: sem cookies não chama nada e segue', async () => {
  resetEnv(); resetClientes();
  supaAuth = { refreshSession: async () => { throw new Error('não devia chamar'); } };
  const res = await mw.middleware(reqMiddleware({}));
  assert.equal(res.status, 200);
  assert.equal(res.cookies.jar.length, 0);
});
