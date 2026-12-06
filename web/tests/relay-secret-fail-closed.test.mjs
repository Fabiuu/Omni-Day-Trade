// Relay: segredo HMAC vazio ou so de espacos FALHA FECHADO (item do PR #153).
// Como rodar: cd web && npx tsc app/api/forex/relay/command/route.ts lib/relay-real.ts \\
//   lib/panel-auth.ts lib/panel-errors-server.ts --outDir /tmp/relay-build --module commonjs \\
//   --target es2022 --skipLibCheck && node --test tests/relay-secret-fail-closed.test.mjs
// Stubba next/server, o guard, o registro de erros e o fetch; nenhuma rede.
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
  if (id.endsWith('lib/panel-errors-server')) {
    return { recordPanelError: async () => {}, recentCommands: async () => [] };
  }
  return origRequire.apply(this, arguments);
};
const base = '/tmp/relay-build';
const { envRelay } = require2(base + '/lib/relay-real.js');
const { POST } = require2(base + '/app/api/forex/relay/command/route.js');
Module.prototype.require = origRequire;

const realFetch = globalThis.fetch;
const envBackup = { ...process.env };
let posts = [];
function setEnv(segredo) {
  process.env.SUPABASE_URL = 'https://x.example';
  process.env.SUPABASE_SERVICE_ROLE_KEY = 'k';
  if (segredo === undefined) delete process.env.ODT_RELAY_HMAC_SECRET;
  else process.env.ODT_RELAY_HMAC_SECRET = segredo;
  posts = [];
  globalThis.fetch = async (url, init) => {
    posts.push({ url, body: JSON.parse(init.body) });
    return { ok: true };
  };
}
function req(body) {
  return { json: async () => body, cookies: { get: () => undefined }, headers: { get: () => null } };
}
test.after(() => {
  globalThis.fetch = realFetch;
  for (const k of Object.keys(process.env)) if (!(k in envBackup)) delete process.env[k];
  Object.assign(process.env, envBackup);
});

const INVALIDOS = [
  ['ausente', undefined],
  ['vazio', ''],
  ['so espacos', '   '],
  ['so quebra de linha', '\n'],
  ['espacos, tab e quebra', '\t \n '],
];

for (const [nome, valor] of INVALIDOS) {
  test(`envRelay recusa segredo ${nome}`, () => {
    setEnv(valor);
    assert.equal(envRelay(), null);
  });
  test(`rota relay/command responde 503 e nao enfileira com segredo ${nome}`, async () => {
    setEnv(valor);
    const r = await POST(req({ kind: 'pause', payload: {} }));
    assert.equal(r.status, 503);
    assert.equal(posts.length, 0);
  });
}

test('envRelay aceita segredo valido e devolve o segredo sem alterar', () => {
  setEnv('segredo-de-teste');
  const e = envRelay();
  assert.ok(e);
  assert.equal(e.segredo, 'segredo-de-teste');
});

test('rota relay/command com segredo valido enfileira um comando assinado', async () => {
  setEnv('segredo-de-teste');
  const r = await POST(req({ kind: 'pause', payload: {} }));
  assert.equal(r.status, 200);
  assert.equal(posts.length, 1);
  assert.match(posts[0].body.sig, /^[0-9a-f]{64}$/);
});
