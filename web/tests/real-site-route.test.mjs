// REAL pelo site (v22x37zd). Como rodar: cd web && npx tsc \
//   app/api/forex/real-site/intencao/route.ts app/api/forex/real-site/confirmar/route.ts \
//   app/api/forex/real-site/desativar/route.ts lib/panel-auth.ts lib/relay-real.ts \
//   --outDir /tmp/route-build --module commonjs --target es2022 --skipLibCheck \
//   && node --test tests/real-site-route.test.mjs
// Stubba next/server, o guard e o fetch; nenhuma rede.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require2 = createRequire(import.meta.url);
const Module = require2('module');
const NextResponseStub = {
  json(body, init) { return { status: (init && init.status) ?? 200, body }; },
};
const origRequire = Module.prototype.require;
Module.prototype.require = function (id) {
  if (id === 'next/server') return { NextResponse: NextResponseStub };
  if (id.endsWith('lib/panel-auth')) {
    return { requireOwner: async () => null, csrfFailure: () => null };
  }
  return origRequire.apply(this, arguments);
};
const base = '/tmp/route-build/app/api/forex/real-site';
const intencao = require2(base + '/intencao/route.js').POST;
const confirmar = require2(base + '/confirmar/route.js').POST;
const desativar = require2(base + '/desativar/route.js').POST;
Module.prototype.require = origRequire;

const realFetch = globalThis.fetch;
const envBackup = { ...process.env };
let posts = [];
function setEnv(on) {
  process.env.SUPABASE_URL = 'https://x.example';
  process.env.SUPABASE_SERVICE_ROLE_KEY = 'k';
  process.env.ODT_RELAY_HMAC_SECRET = 'segredo-de-teste';
  if (on) process.env.OMNIDAYT_REAL_SITE = '1'; else delete process.env.OMNIDAYT_REAL_SITE;
  posts = [];
  globalThis.fetch = async (url, init) => {
    posts.push({ url, body: JSON.parse(init.body) });
    return { ok: true };
  };
}
function req(body) { return { json: async () => body, cookies: { get: () => undefined }, headers: { get: () => null } }; }
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

test('flag OFF: 503 e nada enfileirado', async () => {
  setEnv(false);
  assert.equal((await intencao(req({ stake_usd: '1', limite_usd: '5' }))).status, 503);
  assert.equal((await confirmar(req({}))).status, 503);
  assert.equal(posts.length, 0);
});

test('fluxo completo: intencao -> confirmar enfileira real_ativar sem PIN', async () => {
  setEnv(true);
  const r1 = await intencao(req({ stake_usd: '1.50', limite_usd: '5' }));
  assert.equal(r1.status, 200);
  assert.equal(posts.length, 0);
  await sleep(3200);
  const corpo = { stake_usd: '1.50', limite_usd: '5', confirmacao_1: 'LIGAR REAL',
    confirmacao_2: 'LIGAR REAL', intencao_ts: r1.body.intencao_ts, intencao_token: r1.body.intencao_token };
  const r2 = await confirmar(req(corpo));
  assert.equal(r2.status, 200);
  assert.equal(posts.length, 1);
  const row = posts[0].body;
  assert.equal(row.kind, 'real_ativar');
  assert.equal(row.payload.stake_usd, '1.50');
  const txt = JSON.stringify(row).toLowerCase();
  assert.ok(!txt.includes('pin') && !txt.includes('loginid') && !txt.includes('token'));
});

test('recusas: sem dupla, imediata, valor trocado, token falso', async () => {
  setEnv(true);
  const r1 = await intencao(req({ stake_usd: '2', limite_usd: '10' }));
  const ok = { stake_usd: '2', limite_usd: '10', confirmacao_1: 'LIGAR REAL',
    confirmacao_2: 'LIGAR REAL', intencao_ts: r1.body.intencao_ts, intencao_token: r1.body.intencao_token };
  assert.equal((await confirmar(req(ok))).status, 400); // imediata demais
  await sleep(3200);
  assert.equal((await confirmar(req({ ...ok, confirmacao_2: 'ligar real' }))).status, 400);
  assert.equal((await confirmar(req({ ...ok, confirmacao_1: undefined }))).status, 400);
  assert.equal((await confirmar(req({ ...ok, stake_usd: '3' }))).status, 400);
  assert.equal((await confirmar(req({ ...ok, limite_usd: '99' }))).status, 400);
  assert.equal((await confirmar(req({ ...ok, intencao_token: 'x'.repeat(64) }))).status, 400);
  assert.equal((await confirmar(req({ ...ok, stake_usd: '-1' }))).status, 400);
  assert.equal(posts.length, 0);
});

test('desativar enfileira real_desativar mesmo com flag OFF', async () => {
  setEnv(false);
  assert.equal((await desativar(req({}))).status, 200);
  assert.equal(posts[0].body.kind, 'real_desativar');
});

test.after(() => { globalThis.fetch = realFetch; process.env = envBackup; });
