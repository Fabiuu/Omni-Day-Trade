// o dono: aviso de leitura REAL no painel. Como rodar: igual ao
// relay-painel.test.mjs (tsc para /tmp/relay-painel-build).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const require2 = createRequire(import.meta.url);
const lib = require2('/tmp/relay-painel-build/relay-painel.js');
const status = { ts_epoch: 1500, stop_dono: false };

test('conta REAL: leitura e stats separados, ausente = padrao seguro', () => {
  const a = lib.adaptRelayStatus(status, [], 'frxEURUSD', 1510);
  assert.equal(a.real_somente_leitura, false);
  assert.equal(a.stats_dia_real, null);
  assert.equal(a.contrato_aberto_real, null);
  const b = lib.adaptRelayStatus({ ...status, real_somente_leitura: true,
    stats_dia_real: { trades_dia: 2, x: 'a' }, contrato_aberto_real: { contract_id: 5 } },
    [], 'frxEURUSD', 1510);
  assert.equal(b.real_somente_leitura, true);
  assert.deepEqual(b.stats_dia_real, { trades_dia: 2 });
  assert.equal(b.contrato_aberto_real.contract_id, 5);
});

test('desempenho: passthrough so se for objeto, ausente = null', () => {
  const a = lib.adaptRelayStatus({ ...status, desempenho: { por_conta: { DEMO: { n: 1 } } } },
    [], 'frxEURUSD', 1510);
  assert.equal(a.desempenho.por_conta.DEMO.n, 1);
  assert.equal(lib.adaptRelayStatus({ ...status, desempenho: 'x' }, [], 'frxEURUSD', 1510).desempenho, null);
  assert.equal(lib.adaptRelayStatus(status, [], 'frxEURUSD', 1510).desempenho, null);
});
