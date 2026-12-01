// Como rodar: cd web && npx tsc lib/erros-painel.ts --outDir /tmp/erros-painel-build \
//   --module commonjs --target es2022 --skipLibCheck && node --test tests/erros-painel.test.mjs
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const require2 = createRequire(import.meta.url);
const lib = require2('/tmp/erros-painel-build/erros-painel.js');

test('parseCorpo separa classe, mensagem e solucao', () => {
  const p = lib.parseCorpo('HTTP429: limite de pedidos || SOLUCAO: espere o robo');
  assert.deepEqual(p, { classe: 'HTTP429', mensagem: 'limite de pedidos', solucao: 'espere o robo' });
});

test('sem solucao no corpo usa a generica', () => {
  assert.equal(lib.parseCorpo('algo quebrou').solucao, lib.SOLUCAO_GENERICA);
  assert.equal(lib.parseCorpo(null).solucao, lib.SOLUCAO_GENERICA);
});

test('agrupa por modulo+codigo com contagem e ultimo evento', () => {
  const rows = [
    { ts_epoch: 100, papel: 'FEED_429', modelo: 'gdelt_doc', corpo: 'HTTP429: a || SOLUCAO: s1' },
    { ts_epoch: 300, papel: 'FEED_429', modelo: 'gdelt_doc', corpo: 'HTTP429: b || SOLUCAO: s1' },
    { ts_epoch: 200, papel: 'NET_DOWN', modelo: 'feed', corpo: 'OSError: c || SOLUCAO: s2' },
  ];
  const out = lib.agrupaErros(rows);
  assert.equal(out.length, 2);
  assert.equal(out[0].codigo, 'FEED_429');
  assert.equal(out[0].contagem, 2);
  assert.equal(out[0].ultimo_ts, 300);
  assert.equal(out[0].mensagem, 'b');
});

test('entrada invalida vira lista vazia', () => {
  assert.deepEqual(lib.agrupaErros(null), []);
  assert.deepEqual(lib.agrupaErros([null, 3]), []);
});
