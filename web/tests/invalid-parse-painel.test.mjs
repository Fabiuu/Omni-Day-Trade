// Como rodar: cd web && npx tsc lib/invalid-parse-painel.ts --outDir /tmp/invalid-parse-painel-build \
//   --module commonjs --target es2022 --skipLibCheck && node --test tests/invalid-parse-painel.test.mjs
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const require2 = createRequire(import.meta.url);
const lib = require2('/tmp/invalid-parse-painel-build/invalid-parse-painel.js');

const linhas = [
  { ts_epoch: 100, papel: 'analyst_news', modelo: 'groq/gpt-oss-20b', corpo: '{"x": 1}' },
  { ts_epoch: 300, papel: 'analyst_news', modelo: 'groq/gpt-oss-20b', corpo: 'nao-json' },
  { ts_epoch: 200, papel: 'analyst_news', modelo: 'openrouter/lightning', corpo: 'vazio' },
  { ts_epoch: 400, papel: 'multiround_debate', modelo: 'groq/gpt-oss-20b', corpo: 'outro agente' },
  { ts_epoch: 500, papel: 'WEB_LOG_SELFTEST', modelo: 'web', corpo: 'selftest' },
];

test('agrupa analyst_news por modelo com contagem e ultimo evento', () => {
  const out = lib.agregaInvalidParse(linhas);
  assert.equal(out.length, 2);
  assert.equal(out[0].modelo, 'groq/gpt-oss-20b');
  assert.equal(out[0].contagem, 2);
  assert.equal(out[0].ultimo_ts, 300);
  assert.equal(out[1].modelo, 'openrouter/lightning');
  assert.equal(out[1].contagem, 1);
  assert.equal(out[1].ultimo_ts, 200);
});

test('ordena por contagem decrescente', () => {
  const rows = [
    { ts_epoch: 1, papel: 'analyst_news', modelo: 'a' },
    { ts_epoch: 2, papel: 'analyst_news', modelo: 'b' },
    { ts_epoch: 3, papel: 'analyst_news', modelo: 'b' },
    { ts_epoch: 4, papel: 'analyst_news', modelo: 'b' },
  ];
  const out = lib.agregaInvalidParse(rows);
  assert.deepEqual(out.map((o) => o.modelo), ['b', 'a']);
  assert.equal(out[0].contagem, 3);
});

test('ignora outros papeis, modelo vazio e linhas invalidas', () => {
  const rows = [
    { ts_epoch: 1, papel: 'analyst_news', modelo: '  ' },
    { ts_epoch: 2, papel: 'analyst_news' },
    { ts_epoch: 3, papel: 'risk_debate', modelo: 'groq/gpt-oss-20b' },
    null, 3, 'x',
  ];
  assert.deepEqual(lib.agregaInvalidParse(rows), []);
});

test('entrada invalida vira lista vazia (secao some)', () => {
  assert.deepEqual(lib.agregaInvalidParse(null), []);
  assert.deepEqual(lib.agregaInvalidParse([]), []);
  assert.deepEqual(lib.agregaInvalidParse([{ papel: 'analyst_news', modelo: 'groq/gpt-oss-20b' }].map(() => null)), []);
});
