// v22x36 (bug do deploy Vercel: GET /api/auth/google devolvia 307 /login
// sem cookie PKCE): teste de INTEGRAÇÃO com o @supabase/supabase-js REAL
// do lockfile - só 'next/server' é stubado. Com o código antigo
// (persistSession:false) o auth-js ignora o storage custom, o verifier
// fica vazio e o teste 1 FALHA (redirect /login sem cookie).
// Como rodar (a partir de web/):
//   npx tsc middleware.ts lib/panel-auth.ts app/api/auth/google/route.ts \
//     app/api/auth/callback/route.ts --outDir /tmp/v22x36-auth-build \
//     --module commonjs --target es2022 --skipLibCheck --jsx preserve && \
//   NODE_PATH="$PWD/node_modules" node --test tests/google-login-integracao.test.mjs
// (NODE_PATH: o route.js compilado em /tmp resolve o supabase-js real.)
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

const origRequire = Module.prototype.require;
Module.prototype.require = function (id) {
  if (id === 'next/server') return { NextResponse: NextResponseStub };
  return origRequire.apply(this, arguments); // supabase-js REAL
};
const google = require2(process.env.AUTH_BUILD + '/app/api/auth/google/route.js');
const callback = require2(process.env.AUTH_BUILD + '/app/api/auth/callback/route.js');
Module.prototype.require = origRequire;

const OWNER = 'dono@exemplo.com';

function resetEnv() {
  process.env.SUPABASE_URL = 'https://proj.supabase.co';
  process.env.SUPABASE_ANON_KEY = 'anon-teste';
  delete process.env.PANEL_BASE_URL;
  process.env.PANEL_OWNER_EMAIL = 'dono@exemplo.com'; // v22x37d: dono vem do ambiente (16:28:31)
}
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
function jwtComExp(exp) {
  const payload = Buffer.from(JSON.stringify({ exp })).toString('base64url');
  return `h.${payload}.s`;
}

test('integração SDK real: rota google gera redirect do Supabase com verifier em cookie', async () => {
  resetEnv();
  const res = await google.GET(reqGoogle());
  // FALHA com o código antigo: seria 307 para /login e sem cookie.
  assert.equal(res.status, 307);
  assert.match(res.location, /^https:\/\/proj\.supabase\.co\/auth\/v1\/authorize\?/);
  assert.match(res.location, /provider=google/);
  assert.match(res.location, /code_challenge=/);
  const achado = res.cookies.jar.find((j) => j[0] === 'odt_sb_pkce');
  assert.ok(achado, 'cookie odt_sb_pkce ausente (bug do deploy)');
  const [, valor, opts] = achado;
  assert.ok(valor.length > 10, 'verifier vazio ou curto demais');
  JSON.parse(valor); // o SDK grava JSON.stringify: o cookie carrega verbatim
  assert.equal(opts.httpOnly, true);
  assert.equal(opts.maxAge, 600);
});

test('integração SDK real: callback lê o verifier do cookie e troca o code (round-trip)', async () => {
  resetEnv();
  // 1. início real: captura o verifier gravado pelo SDK via storage
  const res1 = await google.GET(reqGoogle());
  const [, verifierJson] = res1.cookies.jar.find((j) => j[0] === 'odt_sb_pkce');
  const verifier = JSON.parse(verifierJson);
  assert.ok(typeof verifier === 'string' && verifier.length > 10);

  // 2. callback real: stub SÓ do fetch global (troca do code no Supabase)
  const chamadas = [];
  const fetchOriginal = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    chamadas.push({ url: String(url), init });
    return new Response(JSON.stringify({
      access_token: jwtComExp(Math.floor(Date.now() / 1000) + 3600),
      refresh_token: 'rt-integracao',
      token_type: 'bearer',
      expires_in: 3600,
      user: { email: OWNER, email_confirmed_at: '2026-11-23T00:00:00Z', user_metadata: {} },
    }), { status: 200, headers: { 'content-type': 'application/json' } });
  };
  try {
    const res2 = await callback.GET(
      reqCallback({ code: 'code-integracao' }, { odt_sb_pkce: verifierJson })
    );
    assert.equal(res2.status, 307);
    assert.match(res2.location, /\/$/); // raiz, não /login
    const access = res2.cookies.jar.find((j) => j[0] === 'odt_sb_access');
    assert.ok(access, 'cookie de acesso ausente');
  } finally {
    globalThis.fetch = fetchOriginal;
  }
  // o SDK leu o verifier do storage (nosso cookie) e mandou no POST
  assert.equal(chamadas.length, 1);
  assert.match(chamadas[0].url, /\/auth\/v1\/token\?grant_type=pkce/);
  const corpo = JSON.parse(chamadas[0].init.body);
  assert.equal(corpo.auth_code, 'code-integracao');
  assert.equal(corpo.code_verifier, verifier);
});
