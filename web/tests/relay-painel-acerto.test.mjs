// A5 (o dono, 1o update): acerto_direcional no adaptador relay->painel.
// Passthrough sanitizado: total record + aviso string obrigatorios;
// ausente ou deformado = null (a UI nao mostra, nunca inventa numero).
// Como rodar: sh scripts/run_web_tests.sh (RELAY_BUILD setado).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const require2 = createRequire(import.meta.url);
const lib = require2((process.env.RELAY_BUILD || '/tmp/relay-painel-build') + '/relay-painel.js');

const base = { ts_epoch: 1500, stop_dono: false };
const bloco = { total: { sinais: 4, n: 3, acertos: 2, taxa: 0.6667,
                         wilson95: [0.2, 0.94], nulos: 1, sem_candle: 0 },
                aviso: 'AVISO: nao prova vantagem.' };

test('A5: bloco valido passa com aviso obrigatorio', () => {
  const s = lib.adaptRelayStatus({ ...base, acerto_direcional: bloco },
                                 [], 'frxEURUSD', 1510);
  assert.deepEqual(s.acerto_direcional, bloco);
});

test('A5: ausente, sem aviso ou total deformado = null', () => {
  assert.equal(lib.adaptRelayStatus(base, [], 'frxEURUSD', 1510)
               .acerto_direcional, null);
  const semAviso = { total: bloco.total };
  assert.equal(lib.adaptRelayStatus(
    { ...base, acerto_direcional: semAviso }, [], 'frxEURUSD', 1510)
    .acerto_direcional, null);
  assert.equal(lib.adaptRelayStatus(
    { ...base, acerto_direcional: { total: 'x', aviso: 'y' } }, [],
    'frxEURUSD', 1510).acerto_direcional, null);
  assert.equal(lib.adaptRelayStatus(
    { ...base, acerto_direcional: { total: bloco.total, aviso: '' } }, [],
    'frxEURUSD', 1510).acerto_direcional, null);
});
