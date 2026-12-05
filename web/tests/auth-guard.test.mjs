// Teste de unidade do guard de autenticação do painel (v22x4 commit 10).
// Como rodar: cd web && npm ci && npx tsc app/api/forex/stop/route.ts \
//   app/api/forex/relay/trades/route.ts app/api/auth/confirm/route.ts \
//   lib/panel-auth.ts --outDir \
//   /tmp/auth-build --module commonjs --target es2022 --skipLibCheck \
//   && node --test tests/auth-guard.test.mjs
// Stubba 'next/server'; nenhum serviço real é chamado (sem env Supabase
// = fail-closed 401 antes de qualquer rede).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require2 = createRequire(import.meta.url);
const Module = require2('module');

const NextResponseStub = {
  json(body, init) {
    const jar = [];
    return {
      status: (init && init.status) ?? 200, body,
      headers: (init && init.headers) ?? {},
      cookies: { jar, set(n, v, o) { jar.push([n, v, o]); } },
    };
  },
};

// v22x16: comportamento do cliente Supabase stub ajustavel por teste
// (padrao: getUser falha = fail-closed).
let supaAuth = { getUser: async () => ({ data: {}, error: new Error('stub') }) };

const origRequire = Module.prototype.require;
Module.prototype.require = function (id) {
  if (id === 'next/server') return { NextResponse: NextResponseStub };
  if (id === '@supabase/supabase-js') {
    return { createClient: () => ({ auth: supaAuth }) };
  }
  return origRequire.apply(this, arguments);
};
const auth = require2('/tmp/auth-build/lib/panel-auth.js');
const { POST } = require2('/tmp/auth-build/app/api/forex/stop/route.js');
const { GET } = require2('/tmp/auth-build/app/api/forex/relay/trades/route.js');
const { POST: CONFIRM_POST } = require2('/tmp/auth-build/app/api/auth/confirm/route.js');
Module.prototype.require = origRequire;

const supaAuthPadrao = supaAuth;
function resetaSupa() { supaAuth = supaAuthPadrao; }

function reqComJson(headers, body) {
  return {
    cookies: { get: () => undefined },
    headers: { get: (k) => headers[k.toLowerCase()] ?? null },
    nextUrl: { searchParams: { get: () => null } },
    json: async () => body,
  };
}

const envBackup = { ...process.env };
function resetEnv() {
  delete process.env.SUPABASE_URL;
  delete process.env.SUPABASE_ANON_KEY;
  delete process.env.SUPABASE_SERVICE_ROLE_KEY;
  delete process.env.ODT_RELAY_HMAC_SECRET;
  process.env.OMNIDAYT_DEMO_STOP_BRIDGE = '1';
  process.env.PANEL_OWNER_EMAIL = 'dono@exemplo.com'; // v22x37d: dono vem do ambiente (16:28:31)
}
function reqSemSessao(headers = {}) {
  return {
    cookies: { get: () => undefined },
    headers: { get: (k) => headers[k.toLowerCase()] ?? null },
    nextUrl: { searchParams: { get: () => null } },
  };
}

test.after(() => { process.env = envBackup; });

test('sem sessão: POST stop responde 401 e NÃO chama a ponte', async () => {
  resetEnv();
  let fetches = 0;
  const realFetch = globalThis.fetch;
  globalThis.fetch = async () => { fetches++; throw new Error('nao deve chamar'); };
  try {
    const res = await POST(reqSemSessao());
    assert.equal(res.status, 401);
    assert.match(res.body.detail, /Autentica/i);
    assert.equal(fetches, 0);
  } finally { globalThis.fetch = realFetch; }
});

test('sem sessão: GET relay/trades responde 401 (sem vazar dados)', async () => {
  resetEnv();
  const res = await GET(reqSemSessao());
  assert.equal(res.status, 401);
});

test('csrf: Origin de outro host em rota de comando é 403', () => {
  resetEnv();
  const res = auth.csrfFailure(reqSemSessao({
    host: 'painel.example', origin: 'https://evil.example',
  }));
  assert.equal(res.status, 403);
});

test('csrf: Origin do mesmo host passa (null)', () => {
  resetEnv();
  const res = auth.csrfFailure(reqSemSessao({
    host: 'painel.example', origin: 'https://painel.example',
  }));
  assert.equal(res, null);
});

// commit 11 : fail-closed - sem NENHUM sinal de origem
// (Origin/Referer/Sec-Fetch-Site), rota de comando = 403.
test('csrf: sem nenhum header de origem é 403 (fail-closed)', () => {
  resetEnv();
  const res = auth.csrfFailure(reqSemSessao({ host: 'painel.example' }));
  assert.equal(res.status, 403);
});

test('csrf: Referer do mesmo host passa (null)', () => {
  resetEnv();
  const res = auth.csrfFailure(reqSemSessao({
    host: 'painel.example', referer: 'https://painel.example/painel',
  }));
  assert.equal(res, null);
});

test('csrf: Sec-Fetch-Site cross-site é 403', () => {
  resetEnv();
  const res = auth.csrfFailure(reqSemSessao({
    host: 'painel.example', 'sec-fetch-site': 'cross-site',
  }));
  assert.equal(res.status, 403);
});

test('getOwnerSession: sem cookie de acesso = null (fail-closed)', async () => {
  resetEnv();
  const s = await auth.getOwnerSession(reqSemSessao());
  assert.equal(s, null);
});

// v22x16 : /api/auth/confirm - ponte do fluxo padrao Supabase
// Free (fragment #access_token). Arquivo de teste manual que so
// acompanha a regra aprovada (excecao pre-aprovada).
test('confirm: POST sem nenhum header de origem é 403 (csrf fail-closed)', async () => {
  resetEnv(); resetaSupa();
  const res = await CONFIRM_POST(reqComJson({ host: 'painel.example' }, { access_token: 'x' }));
  assert.equal(res.status, 403);
});

test('confirm: sem env Supabase é 401 (fail-closed)', async () => {
  resetEnv(); resetaSupa();
  const res = await CONFIRM_POST(reqComJson(
    { host: 'painel.example', origin: 'https://painel.example' },
    { access_token: 'x' }));
  assert.equal(res.status, 401);
  assert.equal(res.cookies.jar.length, 0);
});

test('confirm: access_token inválido no Supabase é 401 sem cookie', async () => {
  resetEnv(); resetaSupa();
  process.env.SUPABASE_URL = 'https://stub.supabase.co';
  process.env.SUPABASE_ANON_KEY = 'stub';
  const res = await CONFIRM_POST(reqComJson(
    { host: 'painel.example', origin: 'https://painel.example' },
    { access_token: 'token-ruim', refresh_token: 'rt' }));
  assert.equal(res.status, 401);
  assert.equal(res.cookies.jar.length, 0);
});

test('confirm: e-mail fora da allowlist é 401 sem cookie', async () => {
  resetEnv();
  supaAuth = {
    getUser: async () => ({ data: { user: { email: 'intruso@example.com' } }, error: null }),
  };
  process.env.SUPABASE_URL = 'https://stub.supabase.co';
  process.env.SUPABASE_ANON_KEY = 'stub';
  const res = await CONFIRM_POST(reqComJson(
    { host: 'painel.example', origin: 'https://painel.example' },
    { access_token: 'token-alheio', refresh_token: 'rt' }));
  assert.equal(res.status, 401);
  assert.equal(res.cookies.jar.length, 0);
});

test('confirm: dono com access_token válido recebe cookie httpOnly', async () => {
  resetEnv();
  supaAuth = {
    getUser: async () => ({ data: { user: { email: 'dono@exemplo.com' } }, error: null }),
  };
  process.env.SUPABASE_URL = 'https://stub.supabase.co';
  process.env.SUPABASE_ANON_KEY = 'stub';
  const res = await CONFIRM_POST(reqComJson(
    { host: 'painel.example', origin: 'https://painel.example' },
    { access_token: 'token-dono', refresh_token: 'rt-dono' }));
  assert.equal(res.status, 200);
  const nomes = res.cookies.jar.map(([n]) => n).sort();
  assert.deepEqual(nomes, ['odt_sb_access', 'odt_sb_refresh']);
  for (const [, , opts] of res.cookies.jar) {
    assert.equal(opts.httpOnly, true);
    assert.equal(opts.sameSite, 'lax');
  }
});
