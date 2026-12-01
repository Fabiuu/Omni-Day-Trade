// Pacote 5: 503 do PARAR TUDO com real_desativado falho vira resposta propria
// (REAL nao confirmado desligado), nao "ponte indisponivel". Testes antigos
// de stop-route.test.mjs intactos. Mesmo stub de next/server e fetch.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';

const require2 = createRequire(import.meta.url);
const Module = require2('module');
const NextResponseStub = {
  json(body, init) {
    return { status: (init && init.status) ?? 200, body, headers: (init && init.headers) ?? {} };
  },
};
const origRequire = Module.prototype.require;
Module.prototype.require = function (id) {
  if (id === 'next/server') return { NextResponse: NextResponseStub };
  if (id.endsWith('lib/panel-auth')) {
    return { requireOwner: async () => null, csrfFailure: () => null };
  }
  return origRequire.apply(this, arguments);
};
const { POST } = require2('/tmp/route-build/app/api/forex/stop/route.js');
Module.prototype.require = origRequire;
const reqStub = { cookies: { get: () => undefined }, headers: { get: () => null } };
const realFetch = globalThis.fetch;

function prepara(resp) {
  process.env.OMNIDAYT_DEMO_STOP_BRIDGE = '1';
  process.env.OMNIDAYT_DEMO_STOP_URL = 'http://127.0.0.1:8100';
  globalThis.fetch = async () => resp;
}

test('503 com real_desativado falho -> 503 proprio, real_nao_confirmado', async () => {
  prepara({ ok: false, status: 503, json: async () => ({
    stopped: true, ack: true, stop_file_written: true,
    real_desativado: 'falhou:RaizRealAusente', segredo: 'NAO-REPASSAR' }) });
  const res = await POST(reqStub);
  globalThis.fetch = realFetch;
  assert.equal(res.status, 503);
  assert.equal(res.body.real_nao_confirmado, true);
  assert.match(res.body.detail, /REAL não confirmado desligado/);
  assert.equal(res.body.real_desativado, 'falhou:RaizRealAusente');
  assert.equal(res.body.stop_file_written, true);
  assert.ok(!JSON.stringify(res.body).includes('NAO-REPASSAR'));
});

test('503 sem real_desativado segue como ponte indisponivel (generico)', async () => {
  prepara({ ok: false, status: 503, json: async () => ({ error: 'x' }) });
  const res = await POST(reqStub);
  globalThis.fetch = realFetch;
  assert.equal(res.status, 503);
  assert.match(res.body.detail, /indispon/i);
  assert.equal(res.body.real_nao_confirmado, undefined);
});

test('painel: mensagem vermelha REAL NAO CONFIRMADO DESLIGADO ligada ao flag', () => {
  const tsx = readFileSync(new URL('../app/ForexStatusPanel.tsx', import.meta.url), 'utf8');
  const css = readFileSync(new URL('../app/v7.css', import.meta.url), 'utf8');
  assert.match(tsx, /REAL NÃO CONFIRMADO DESLIGADO/);
  assert.match(tsx, /j\.real_nao_confirmado/);
  assert.match(tsx, /v7-stopmsg-erro/);
  assert.match(css, /\.v7-stopmsg-erro\{[^}]*#b3121f/);
});
