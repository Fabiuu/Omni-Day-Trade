// Teste da base URL nas rotas de auth (preview login): /api/auth/google
// (redirectTo) e /api/auth/login (emailRedirectTo) derivam a base da
// origem da requisição (new URL(request.url).origin), com PANEL_BASE_URL
// só como fallback. Um request vindo de https://x-preview.vercel.app
// gera redirectTo/emailRedirectTo nesse mesmo host.
// Como rodar: cd web && npx tsc lib/panel-auth.ts \
//   app/api/auth/google/route.ts app/api/auth/login/route.ts \
//   --outDir /tmp/v22x31-auth-build --module commonjs --target es2022 \
//   --skipLibCheck && node --test tests/auth-base-url.test.mjs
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
};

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
const login = require2('/tmp/v22x31-auth-build/app/api/auth/login/route.js');
Module.prototype.require = origRequire;

const OWNER = 'dono@exemplo.com';
const PREVIEW = 'https://x-preview.vercel.app';

function resetEnv() {
  process.env.SUPABASE_URL = 'https://proj.supabase.co';
  process.env.SUPABASE_ANON_KEY = 'anon-teste';
  delete process.env.PANEL_BASE_URL;
  process.env.PANEL_OWNER_EMAIL = OWNER;
}
function resetClientes() { clientesCriados = []; }

function reqGoogle(url) {
  return { url, cookies: makeJar(), nextUrl: { searchParams: { get: () => null } } };
}
function reqLogin(url, email) {
  return {
    url,
    json: async () => ({ email }),
    cookies: makeJar(),
    nextUrl: { searchParams: { get: () => null } },
  };
}

function stubGoogle(captura) {
  return {
    signInWithOAuth: async ({ options }) => {
      captura.redirectTo = options.redirectTo;
      clientesCriados[0]._opts.auth.storage.setItem('sb-proj-auth-token-code-verifier', 'verifier-abc');
      return { data: { url: 'https://accounts.google.com/o/oauth2/auth?x=1' }, error: null };
    },
  };
}

function stubLogin(captura) {
  return {
    signInWithOtp: async ({ options }) => {
      captura.emailRedirectTo = options.emailRedirectTo;
      return { data: {}, error: null };
    },
  };
}

test('google: request de preview gera redirectTo no host do preview', async () => {
  resetEnv(); resetClientes();
  const captura = {};
  supaAuth = stubGoogle(captura);
  const res = await google.GET(reqGoogle(`${PREVIEW}/api/auth/google`));
  assert.equal(res.status, 307);
  assert.equal(captura.redirectTo, `${PREVIEW}/api/auth/callback`);
});

test('google: origem da requisição vence PANEL_BASE_URL fixo', async () => {
  resetEnv(); resetClientes();
  process.env.PANEL_BASE_URL = 'https://omni-day-trade-panel.vercel.app';
  const captura = {};
  supaAuth = stubGoogle(captura);
  const res = await google.GET(reqGoogle(`${PREVIEW}/api/auth/google`));
  assert.equal(res.status, 307);
  assert.equal(captura.redirectTo, `${PREVIEW}/api/auth/callback`);
});

test('google: origem indisponível usa PANEL_BASE_URL como fallback', async () => {
  resetEnv(); resetClientes();
  process.env.PANEL_BASE_URL = 'https://omni-day-trade-panel.vercel.app';
  const captura = {};
  supaAuth = stubGoogle(captura);
  const res = await google.GET(reqGoogle('file:///api/auth/google'));
  assert.equal(res.status, 307);
  assert.equal(captura.redirectTo, 'https://omni-day-trade-panel.vercel.app/api/auth/callback');
});

test('google: origem indisponível e sem PANEL_BASE_URL usa o placeholder', async () => {
  resetEnv(); resetClientes();
  const captura = {};
  supaAuth = stubGoogle(captura);
  const res = await google.GET(reqGoogle('file:///api/auth/google'));
  assert.equal(res.status, 307);
  assert.equal(captura.redirectTo, 'https://seu-painel.vercel.app/api/auth/callback');
});

test('login: request de preview gera emailRedirectTo no host do preview', async () => {
  resetEnv(); resetClientes();
  const captura = {};
  supaAuth = stubLogin(captura);
  const res = await login.POST(reqLogin(`${PREVIEW}/api/auth/login`, OWNER));
  assert.equal(res.status, 200);
  assert.equal(res.body.ok, true);
  assert.equal(captura.emailRedirectTo, `${PREVIEW}/auth/confirm`);
});

test('login: origem indisponível usa PANEL_BASE_URL como fallback', async () => {
  resetEnv(); resetClientes();
  process.env.PANEL_BASE_URL = 'https://omni-day-trade-panel.vercel.app';
  const captura = {};
  supaAuth = stubLogin(captura);
  const res = await login.POST(reqLogin('file:///api/auth/login', OWNER));
  assert.equal(res.status, 200);
  assert.equal(captura.emailRedirectTo, 'https://omni-day-trade-panel.vercel.app/auth/confirm');
});
