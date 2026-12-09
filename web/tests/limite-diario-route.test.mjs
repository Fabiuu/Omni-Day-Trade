// item 9: rota relay/command aceita set_limite_diario / set_limite_sessao
// com formato pinado ("" = limpar), origem 'humano' e confirmacao_ts;
// recusa formato, origem e confirmacao invalidos sem enfileirar.
// Como rodar: cd web && bash scripts/run_web_tests.sh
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
const { POST } = require2(base + '/app/api/forex/relay/command/route.js');
Module.prototype.require = origRequire;

const realFetch = globalThis.fetch;
const envBackup = { ...process.env };
let posts = [];
function setEnv() {
  process.env.SUPABASE_URL = 'https://x.example';
  process.env.SUPABASE_SERVICE_ROLE_KEY = 'k';
  process.env.ODT_RELAY_HMAC_SECRET = 'segredo-de-teste';
  posts = [];
  globalThis.fetch = async (url, init) => {
    posts.push({ url, body: JSON.parse(init.body) });
    return { ok: true };
  };
}
function req(body) {
  return { json: async () => body, cookies: { get: () => undefined }, headers: { get: () => null } };
}
test.beforeEach(() => setEnv());
test.after(() => {
  globalThis.fetch = realFetch;
  for (const k of Object.keys(process.env)) if (!(k in envBackup)) delete process.env[k];
  Object.assign(process.env, envBackup);
});

// item 9 (#228): origem por limite — o painel envia tambem a chave
// `<chave>_origem` ('humano') junto com a global `origem`; a rota
// valida as duas fail-closed (sem a propria nao enfileira).
const AGORA = Math.floor(Date.now() / 1000);
const payloadValido = (chave, valor) => ({
  [chave]: valor, origem: 'humano', [chave + '_origem']: 'humano',
  confirmacao_ts: AGORA,
});

for (const [kind, chave] of [['set_limite_diario', 'limite_perda_diaria_usd'],
                             ['set_limite_sessao', 'limite_perda_sessao_usd']]) {
  test(`rota enfileira ${kind} com valor valido`, async () => {
    const r = await POST(req({ kind, payload: payloadValido(chave, '10') }));
    assert.equal(r.status, 200);
    assert.equal(posts.length, 1);
    assert.equal(posts[0].body.kind, kind);
    assert.equal(posts[0].body.payload[chave], '10');
    assert.equal(posts[0].body.payload.origem, 'humano');
    assert.equal(posts[0].body.payload[chave + '_origem'], 'humano');
    assert.equal(posts[0].body.payload.confirmacao_ts, AGORA);
    assert.match(posts[0].body.sig, /^[0-9a-f]{64}$/);
  });

  test(`rota enfileira ${kind} com string vazia (limpar)`, async () => {
    const r = await POST(req({ kind, payload: payloadValido(chave, '') }));
    assert.equal(r.status, 200);
    assert.equal(posts.length, 1);
    assert.equal(posts[0].body.payload[chave], '');
  });

  for (const [nome, valor] of [['zero', '0'], ['negativo', '-3'],
                               ['tres casas', '1.005'], ['numero', 2.5],
                               ['lixo', 'abc'], ['ausente', undefined]]) {
    test(`rota recusa ${kind} com valor ${nome} sem enfileirar`, async () => {
      const p = payloadValido(chave, '10');
      if (valor === undefined) delete p[chave]; else p[chave] = valor;
      const r = await POST(req({ kind, payload: p }));
      assert.equal(r.status, 400);
      assert.equal(posts.length, 0);
    });
  }

  for (const [nome, origem] of [['ausente', undefined], ['agente', 'agente'],
                                ['vazia', '']]) {
    test(`rota recusa ${kind} com origem ${nome} sem enfileirar`, async () => {
      const p = payloadValido(chave, '10');
      if (origem === undefined) delete p.origem; else p.origem = origem;
      const r = await POST(req({ kind, payload: p }));
      assert.equal(r.status, 400);
      assert.equal(posts.length, 0);
    });
  }

  // #228: a origem propria do limite tambem e obrigatoria ('humano').
  for (const [nome, origem] of [['ausente', undefined], ['agente', 'agente'],
                                ['vazia', '']]) {
    test(`rota recusa ${kind} com origem propria ${nome} sem enfileirar`, async () => {
      const p = payloadValido(chave, '10');
      const propria = chave + '_origem';
      if (origem === undefined) delete p[propria]; else p[propria] = origem;
      const r = await POST(req({ kind, payload: p }));
      assert.equal(r.status, 400);
      assert.equal(posts.length, 0);
    });
  }

  for (const [nome, cts] of [['ausente', undefined], ['zero', 0],
                             ['negativo', -1], ['string', String(AGORA)],
                             ['float', AGORA + 0.5]]) {
    test(`rota recusa ${kind} com confirmacao_ts ${nome} sem enfileirar`, async () => {
      const p = payloadValido(chave, '10');
      if (cts === undefined) delete p.confirmacao_ts; else p.confirmacao_ts = cts;
      const r = await POST(req({ kind, payload: p }));
      assert.equal(r.status, 400);
      assert.equal(posts.length, 0);
    });
  }
}
