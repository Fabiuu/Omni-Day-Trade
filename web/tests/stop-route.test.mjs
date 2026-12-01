// Teste de unidade da rota POST /api/forex/stop (ponte STOP dedicada, flag OFF).
// Como rodar: cd web && npm ci && npx tsc app/api/forex/stop/route.ts \
//   lib/panel-auth.ts --outDir /tmp/route-build --module commonjs \
//   --target es2022 --skipLibCheck \
//   && node --test tests/stop-route.test.mjs
// O teste stubba 'next/server' e o fetch global; nenhum servico real e chamado.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require2 = createRequire(import.meta.url);
const Module = require2('module');

const captured = { jsonCalls: [] };
const NextResponseStub = {
  json(body, init) {
    const res = { status: (init && init.status) ?? 200, body, headers: (init && init.headers) ?? {} };
    captured.jsonCalls.push(res);
    return res;
  },
};

const origRequire = Module.prototype.require;
Module.prototype.require = function (id) {
  if (id === 'next/server') return { NextResponse: NextResponseStub };
  // v22x4 commit 10 (o dono): a rota ganhou guard de sessao
  // (401 antes de tudo; coberto em tests/auth-guard.test.mjs) - aqui
  // o guard e stubbado LIBERANDO para testar o contrato antigo da
  // ponte (flag/loopback/503) isoladamente.
  if (id.endsWith('lib/panel-auth')) {
    return { requireOwner: async () => null, csrfFailure: () => null };
  }
  return origRequire.apply(this, arguments);
};
const reqStub = { cookies: { get: () => undefined }, headers: { get: () => null } };
const { POST } = require2('/tmp/route-build/app/api/forex/stop/route.js');
Module.prototype.require = origRequire;

const realFetch = globalThis.fetch;
const envBackup = { ...process.env };

function resetEnv() {
  delete process.env.OMNIDAYT_DEMO_STOP_BRIDGE;
  delete process.env.OMNIDAYT_DEMO_STOP_URL;
}

test('flag OFF -> 503 desabilitada, sem fetch', async () => {
  resetEnv();
  let fetches = 0;
  globalThis.fetch = async () => { fetches++; throw new Error('nao deve chamar'); };
  const res = await POST(reqStub);
  assert.equal(res.status, 503);
  assert.match(res.body.detail, /desabilitada/i);
  assert.equal(fetches, 0);
});

test('flag ON com URL nao-loopback -> 500, sem fetch', async () => {
  resetEnv();
  process.env.OMNIDAYT_DEMO_STOP_BRIDGE = '1';
  process.env.OMNIDAYT_DEMO_STOP_URL = 'http://192.168.0.10:8100';
  let fetches = 0;
  globalThis.fetch = async () => { fetches++; throw new Error('nao deve chamar'); };
  const res = await POST(reqStub);
  assert.equal(res.status, 500);
  assert.match(res.body.detail, /loopback/i);
  assert.equal(fetches, 0);
});

test('flag ON com userinfo disfarcado (127.0.0.1@evil) -> 500, sem fetch', async () => {
  resetEnv();
  process.env.OMNIDAYT_DEMO_STOP_BRIDGE = '1';
  process.env.OMNIDAYT_DEMO_STOP_URL = 'http://127.0.0.1@evil.example:8100';
  let fetches = 0;
  globalThis.fetch = async () => { fetches++; throw new Error('nao deve chamar'); };
  const res = await POST(reqStub);
  assert.equal(res.status, 500);
  assert.match(res.body.detail, /loopback/i);
  assert.equal(fetches, 0);
});

test('flag ON com URL invalida -> 500, sem fetch', async () => {
  resetEnv();
  process.env.OMNIDAYT_DEMO_STOP_BRIDGE = '1';
  process.env.OMNIDAYT_DEMO_STOP_URL = '::nao-e-url::';
  let fetches = 0;
  globalThis.fetch = async () => { fetches++; throw new Error('nao deve chamar'); };
  const res = await POST(reqStub);
  assert.equal(res.status, 500);
  assert.equal(fetches, 0);
});

test('flag ON loopback + backend ok -> repassa JSON com no-store e POST dedicado', async () => {
  resetEnv();
  process.env.OMNIDAYT_DEMO_STOP_BRIDGE = '1';
  process.env.OMNIDAYT_DEMO_STOP_URL = 'http://127.0.0.1:8100';
  const calls = [];
  globalThis.fetch = async (url, opts) => {
    calls.push({ url, opts });
    return { ok: true, json: async () => ({ stopped: true, acknowledged: true }) };
  };
  const res = await POST(reqStub);
  assert.equal(res.status, 200);
  assert.deepEqual(res.body, { stopped: true, acknowledged: true });
  assert.equal(res.headers['Cache-Control'], 'no-store');
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, 'http://127.0.0.1:8100/forex/demo/stop');
  assert.equal(calls[0].opts.method, 'POST');
  assert.equal(calls[0].opts.cache, 'no-store');
  assert.ok(calls[0].opts.signal, 'AbortSignal presente (timeout 3s)');
  assert.equal(calls[0].opts.signal.aborted, false);
});

test('flag ON loopback + backend !ok -> 503 indisponivel', async () => {
  resetEnv();
  process.env.OMNIDAYT_DEMO_STOP_BRIDGE = '1';
  globalThis.fetch = async () => ({ ok: false, status: 500, json: async () => ({}) });
  const res = await POST(reqStub);
  assert.equal(res.status, 503);
  assert.match(res.body.detail, /indispon/i);
});

test('flag ON loopback + fetch aborta (timeout) -> 503 indisponivel', async () => {
  resetEnv();
  process.env.OMNIDAYT_DEMO_STOP_BRIDGE = '1';
  globalThis.fetch = async (url, opts) => {
    const err = new Error('aborted');
    err.name = 'AbortError';
    throw err;
  };
  const res = await POST(reqStub);
  assert.equal(res.status, 503);
  assert.match(res.body.detail, /indispon/i);
});

test('cleanup', () => {
  globalThis.fetch = realFetch;
  for (const k of Object.keys(process.env)) if (!(k in envBackup)) delete process.env[k];
});
