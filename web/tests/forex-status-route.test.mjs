// Teste de unidade da rota GET /api/forex/status (proxy p/ o relay no PC).
// Como rodar: cd web && npm ci && bash scripts/run_web_tests.sh
// (o script compila a rota p/ /tmp/route-build; o teste stubba
// 'next/server', lib/panel-auth e o fetch global; nenhum servico real e
// chamado).
// #323: PC/relay inalcancavel -> 200 {pc:'offline'} em vez de 503; o caso
// online (relay respondendo) continua 200 com o status ao vivo.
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
  // auth coberta em tests/auth-guard.test.mjs; aqui o guard e stubbado
  // LIBERANDO para testar o contrato da rota isoladamente.
  if (id.endsWith('lib/panel-auth')) {
    return { requireOwner: async () => null, csrfFailure: () => null };
  }
  return origRequire.apply(this, arguments);
};
function makeReq(symbol) {
  return { nextUrl: { searchParams: new URLSearchParams(symbol ? { symbol } : {}) } };
}
const { GET } = require2('/tmp/route-build/app/api/forex/status/route.js');
Module.prototype.require = origRequire;

const realFetch = globalThis.fetch;

test('origem sem resposta (conexao) -> 200 pc:offline com diagnostico', async () => {
  let fetches = 0;
  globalThis.fetch = async () => { fetches++; throw new Error('ECONNREFUSED'); };
  const res = await GET(makeReq('frxEURUSD'));
  assert.equal(fetches, 1);
  assert.equal(res.status, 200);
  assert.equal(res.body.pc, 'offline');
  assert.equal(res.body.origem.tipo, 'conexao');
  assert.equal(res.body.origem.codigo, null);
  assert.ok(Number.isInteger(res.body.origem.latencia_ms) && res.body.origem.latencia_ms >= 0);
});

test('origem timeout -> 504, sem mascarar como pc:offline', async () => {
  globalThis.fetch = async () => { const e = new Error('abort'); e.name = 'AbortError'; throw e; };
  const res = await GET(makeReq('frxEURUSD'));
  assert.equal(res.status, 504);
  assert.equal(res.body.pc, undefined);
  assert.deepEqual([res.body.origem.tipo, res.body.origem.codigo], ['timeout', null]);
});

test('origem responde nao-2xx -> 502 com codigo da origem', async () => {
  globalThis.fetch = async () => ({ ok: false, status: 503, json: async () => ({}) });
  const res = await GET(makeReq('frxEURUSD'));
  assert.equal(res.status, 502);
  assert.equal(res.body.pc, undefined);
  assert.deepEqual([res.body.origem.tipo, res.body.origem.codigo], ['http', 503]);
});

test('origem ok mas payload invalido -> 502 payload_invalido', async () => {
  globalThis.fetch = async () => ({ ok: true, status: 200, json: async () => { throw new Error('bad json'); } });
  const res = await GET(makeReq('frxEURUSD'));
  assert.equal(res.status, 502);
  assert.equal(res.body.pc, undefined);
  assert.deepEqual([res.body.origem.tipo, res.body.origem.codigo], ['payload_invalido', 200]);
});

test('relay online -> 200 com o status ao vivo (passthrough, sem tocar)', async () => {
  const vivo = { schema_version: 1, symbol: 'frxEURUSD', conta: 'DEMO', agents: [] };
  let url = '';
  globalThis.fetch = async (u) => { url = String(u); return { ok: true, status: 200, json: async () => vivo }; };
  const res = await GET(makeReq('frxEURUSD'));
  assert.match(url, /forex\/status\?symbol=frxEURUSD/);
  assert.equal(res.status, 200);
  assert.deepEqual(res.body, vivo);
  assert.equal(res.headers['Cache-Control'], 'no-store');
});

test('simbolo invalido -> 422, sem fetch', async () => {
  let fetches = 0;
  globalThis.fetch = async () => { fetches++; throw new Error('nao deve chamar'); };
  const res = await GET(makeReq('frxXXX'));
  assert.equal(res.status, 422);
  assert.equal(res.body.detail, 'Ativo inválido');
  assert.equal(fetches, 0);
});

test('sem simbolo -> usa frxEURUSD por padrao', async () => {
  let url = '';
  globalThis.fetch = async (u) => { url = String(u); return { ok: true, status: 200, json: async () => ({}) }; };
  await GET(makeReq());
  assert.match(url, /symbol=frxEURUSD/);
});

process.on('exit', () => { globalThis.fetch = realFetch; });
