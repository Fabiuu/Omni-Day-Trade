// Teste funcional mockado do login por link mágico (frentes 5/6):
// POST /api/auth/confirm (fragment access_token validado no
// Supabase), error/error_description negando sem cookie, maxAge do
// cookie vindo do expires_at da sessão e middleware com refresh
// concorrente deduplicado + só invalid_grant limpando cookies.
// Nenhum serviço real é chamado: 'next/server' e
// '@supabase/supabase-js' são stubados (mesmo padrão dos demais
// testes de auth). Builds: /tmp/auth-build (confirm) e
// /tmp/v22x31-auth-build (middleware/callback), ver
// scripts/run_web_tests.sh.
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
    return { status: (init && init.status) ?? 200, body, cookies: makeJar() };
  },
  redirect(url) {
    return { status: 307, location: String(url), cookies: makeJar() };
  },
  next(init) {
    return { status: 200, request: init && init.request, cookies: makeJar() };
  },
};

let supaAuth = {};
const origRequire = Module.prototype.require;
Module.prototype.require = function (id) {
  if (id === 'next/server') return { NextResponse: NextResponseStub };
  if (id === '@supabase/supabase-js') {
    return { createClient: () => ({ auth: supaAuth }) };
  }
  return origRequire.apply(this, arguments);
};
const { POST: confirmPOST } = require2(
  '/tmp/auth-build/app/api/auth/confirm/route.js');
const mw = require2('/tmp/v22x31-auth-build/middleware.js');
const callback = require2(
  '/tmp/v22x31-auth-build/app/api/auth/callback/route.js');
Module.prototype.require = origRequire;

const OWNER = 'dono@exemplo.com';

function resetEnv() {
  process.env.SUPABASE_URL = 'https://proj.supabase.co';
  process.env.SUPABASE_ANON_KEY = 'anon-teste';
  process.env.PANEL_OWNER_EMAIL = OWNER;
}

function reqConfirm(body) {
  return {
    url: 'https://painel/api/auth/confirm',
    cookies: makeJar(),
    headers: {
      get: (k) => ({
        host: 'painel', origin: 'https://painel',
        'sec-fetch-site': 'same-origin',
      })[k.toLowerCase()] ?? null,
    },
    nextUrl: { searchParams: { get: () => null } },
    json: async () => body,
  };
}

function reqMiddleware(cookies = {}) {
  return {
    url: 'https://painel/', cookies: makeJar(cookies),
    headers: { get: () => null },
  };
}

function jwtComExp(exp) {
  const payload = Buffer.from(JSON.stringify({ exp })).toString('base64url');
  return `h.${payload}.s`;
}

test('magic link: fragment do dono vira sessão com maxAge do expires_at', async () => {
  resetEnv();
  const agora = Math.floor(Date.now() / 1000);
  supaAuth = {
    getUser: async (at) => {
      assert.equal(at, 'at-magico');
      return { data: { user: { email: OWNER } }, error: null };
    },
  };
  const res = await confirmPOST(reqConfirm({
    access_token: 'at-magico', refresh_token: 'rt-magico',
    expires_at: agora + 900, expires_in: 900,
  }));
  assert.equal(res.status, 200);
  const jar = new Map(res.cookies.jar.map((j) => [j[0], j]));
  assert.equal(jar.get('odt_sb_access')[1], 'at-magico');
  // maxAge segue o expires_at (900s), não o fixo de 1h.
  assert.ok(Math.abs(jar.get('odt_sb_access')[2].maxAge - 900) <= 2,
    `maxAge=${jar.get('odt_sb_access')[2].maxAge}`);
  assert.equal(jar.get('odt_sb_refresh')[2].maxAge, 30 * 24 * 3600);
});

test('magic link: error_description no corpo nega sem cookie nem eco', async () => {
  resetEnv();
  supaAuth = {
    getUser: async () => { throw new Error('não devia chamar'); },
  };
  const res = await confirmPOST(reqConfirm({
    error: 'access_denied',
    error_description: 'Email link is invalid or has expired',
    access_token: 'at-magico',
  }));
  assert.equal(res.status, 401);
  assert.equal(res.cookies.jar.length, 0);
  assert.ok(!JSON.stringify(res.body).includes('expired'));
});

test('magic link: token_hash expirado (verifyOtp erro) nega sem cookie', async () => {
  resetEnv();
  supaAuth = {
    verifyOtp: async () => ({
      data: {}, error: new Error('Token has expired or is invalid'),
    }),
  };
  const res = await confirmPOST(reqConfirm({
    token_hash: 'th-morto', type: 'magiclink',
  }));
  assert.equal(res.status, 401);
  assert.equal(res.cookies.jar.length, 0);
});

test('callback: error_description na query volta ao login sem cookie', async () => {
  resetEnv();
  supaAuth = {
    verifyOtp: async () => { throw new Error('não devia chamar'); },
    exchangeCodeForSession: async () => { throw new Error('não devia chamar'); },
  };
  const params = {
    error: 'access_denied',
    error_description: 'Email link is invalid or has expired',
    token_hash: 'th-morto',
  };
  const res = await callback.GET({
    url: 'https://painel/api/auth/callback',
    cookies: makeJar(),
    nextUrl: { searchParams: { get: (k) => params[k] ?? null } },
  });
  assert.match(res.location, /\/login$/);
  assert.equal(res.cookies.jar.length, 0);
});

test('middleware: refresh concorrente com o mesmo token chama 1 vez só', async () => {
  resetEnv();
  const agora = Math.floor(Date.now() / 1000);
  let chamou = 0;
  let libera;
  const trava = new Promise((r) => { libera = r; });
  supaAuth = {
    refreshSession: async ({ refresh_token }) => {
      chamou++;
      assert.equal(refresh_token, 'rt-concorrente');
      await trava;
      return {
        data: {
          user: { email: OWNER },
          session: {
            access_token: jwtComExp(agora + 1800),
            refresh_token: 'rt-novo', expires_at: agora + 1800,
          },
        },
        error: null,
      };
    },
  };
  const mk = () => reqMiddleware({
    odt_sb_access: jwtComExp(agora - 10),
    odt_sb_refresh: 'rt-concorrente',
  });
  const reqs = [mk(), mk(), mk()];
  const promessas = reqs.map((r) => mw.middleware(r));
  // Deixa os três entrarem no middleware antes de liberar o refresh.
  await new Promise((r) => setImmediate(r));
  libera();
  const respostas = await Promise.all(promessas);
  assert.equal(chamou, 1);
  for (const [i, res] of respostas.entries()) {
    const jar = new Map(res.cookies.jar.map((j) => [j[0], j]));
    assert.equal(jar.get('odt_sb_refresh')[1], 'rt-novo');
    // maxAge do expires_at da sessão renovada (1800s), não 1h fixo.
    assert.ok(Math.abs(jar.get('odt_sb_access')[2].maxAge - 1800) <= 2,
      `req ${i} maxAge=${jar.get('odt_sb_access')[2].maxAge}`);
    assert.equal(reqs[i].cookies.get('odt_sb_refresh').value, 'rt-novo');
  }
});

test('middleware: invalid_grant limpa, transitório mantém (mesmo token)', async () => {
  resetEnv();
  const erroGrant = new Error('invalid_grant');
  erroGrant.code = 'invalid_grant';
  supaAuth = {
    refreshSession: async () => ({ data: {}, error: erroGrant }),
  };
  let res = await mw.middleware(
    reqMiddleware({ odt_sb_refresh: 'rt-morto-2' }));
  let jar = new Map(res.cookies.jar.map((j) => [j[0], j]));
  assert.equal(jar.get('odt_sb_access')[2].maxAge, 0);
  assert.equal(jar.get('odt_sb_refresh')[2].maxAge, 0);

  supaAuth = {
    refreshSession: async () => ({
      data: {}, error: new Error('503 upstream'),
    }),
  };
  res = await mw.middleware(reqMiddleware({ odt_sb_refresh: 'rt-vivo-2' }));
  assert.equal(res.cookies.jar.length, 0);
});
