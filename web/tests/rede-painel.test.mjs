// Estado de rede do launcher no painel ("sem rede, tentando de novo").
// Como rodar: cd web && bash scripts/run_web_tests.sh
// (o script compila lib/relay-painel.ts para /tmp/relay-painel-build,
// caminho que os testes .mjs usam).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const require2 = createRequire(import.meta.url);
const lib = require2('/tmp/relay-painel-build/relay-painel.js');

const REDE_MSG = 'sem rede, tentando de novo';
const trades = [];
const statusBase = { ts_epoch: 1500, stop_dono: false };

test('adapter: rede exata passa, qualquer outro valor vira null (nunca inventa)', () => {
  const comRede = lib.adaptRelayStatus({ ...statusBase, rede: REDE_MSG, rede_desde: 1400 }, trades, 'frxEURUSD', 1510);
  assert.equal(comRede.rede, REDE_MSG);
  assert.equal(comRede.rede_desde, 1400);
  const outra = lib.adaptRelayStatus({ ...statusBase, rede: 'sem rede', rede_desde: 1400 }, trades, 'frxEURUSD', 1510);
  assert.equal(outra.rede, null);
  assert.equal(outra.rede_desde, 1400);
  const semChave = lib.adaptRelayStatus(statusBase, trades, 'frxEURUSD', 1510);
  assert.equal(semChave.rede, null);
  assert.equal(semChave.rede_desde, null);
  const tipoErrado = lib.adaptRelayStatus({ ...statusBase, rede: 1, rede_desde: '1400' }, trades, 'frxEURUSD', 1510);
  assert.equal(tipoErrado.rede, null);
  assert.equal(tipoErrado.rede_desde, null);
});

test('adapter: rede_desde aceita epoch numerico (floor) e rejeita o resto', () => {
  for (const ruim of [0, -5, '1400', true]) {
    const s = lib.adaptRelayStatus({ ...statusBase, rede: REDE_MSG, rede_desde: ruim }, trades, 'frxEURUSD', 1510);
    assert.equal(s.rede_desde, null);
  }
  // o launcher grava rede_desde como float (round(agora(), 3)): floor, nao rejeita
  const fl = lib.adaptRelayStatus({ ...statusBase, rede: REDE_MSG, rede_desde: 1400.5 }, trades, 'frxEURUSD', 1510);
  assert.equal(fl.rede_desde, 1400);
});

test('redeEstado: semRede so com a mensagem exata; haSegundos desde rede_desde', () => {
  assert.deepEqual(lib.redeEstado(REDE_MSG, 1400, 1510), { semRede: true, desde: 1400, haSegundos: 110 });
  assert.deepEqual(lib.redeEstado(null, null, 1510), { semRede: false, desde: null, haSegundos: null });
  assert.deepEqual(lib.redeEstado('sem rede', 1400, 1510), { semRede: false, desde: null, haSegundos: null });
  // mensagem sem epoch: semRede, mas sem tempo (nunca inventa)
  assert.deepEqual(lib.redeEstado(REDE_MSG, null, 1510), { semRede: true, desde: null, haSegundos: null });
  // epoch no futuro: haSegundos nunca negativo
  assert.deepEqual(lib.redeEstado(REDE_MSG, 1600, 1510), { semRede: true, desde: 1600, haSegundos: 0 });
  assert.deepEqual(lib.redeEstado(REDE_MSG, 1510, 1510), { semRede: true, desde: 1510, haSegundos: 0 });
});
