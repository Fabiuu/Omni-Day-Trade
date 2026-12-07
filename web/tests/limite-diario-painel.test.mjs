// item 9: adapter publica limites de perda (sessao + diario) e
// real_ativo do relay; limiteDiarioEstado deriva os 3 estados da
// celula LIMITE DIARIO (sem limite / configurado / limite atingido).
// Como rodar: cd web && bash scripts/run_web_tests.sh
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const require2 = createRequire(import.meta.url);
const lib = require2('/tmp/relay-painel-build/relay-painel.js');

const status = { ts_epoch: 1500, stop_dono: false };

test('status adaptado: limites ativo + pendente e real_ativo', () => {
  const s = lib.adaptRelayStatus({
    ...status,
    limite_perda_diaria_usd: '10',
    limite_perda_diaria_usd_pendente: '20',
    limite_perda_sessao_usd: '5',
    limite_perda_sessao_usd_pendente: '7.50',
    real_ativo: true,
  }, [], 'frxEURUSD', 1510);
  assert.equal(s.limite_perda_diaria_usd, '10');
  assert.equal(s.limite_perda_diaria_usd_pendente, '20');
  assert.equal(s.limite_perda_sessao_usd, '5');
  assert.equal(s.limite_perda_sessao_usd_pendente, '7.50');
  assert.equal(s.real_ativo, true);
});

test('status adaptado: sem limites = null e real_ativo false', () => {
  const s = lib.adaptRelayStatus(status, [], 'frxEURUSD', 1510);
  assert.equal(s.limite_perda_diaria_usd, null);
  assert.equal(s.limite_perda_diaria_usd_pendente, null);
  assert.equal(s.limite_perda_sessao_usd, null);
  assert.equal(s.limite_perda_sessao_usd_pendente, null);
  assert.equal(s.real_ativo, false);
});

test('status adaptado: limite invalido nao vaza (0, lixo, numero)', () => {
  const s = lib.adaptRelayStatus({
    ...status,
    limite_perda_diaria_usd: '0',
    limite_perda_diaria_usd_pendente: 'abc',
    limite_perda_sessao_usd: 5,
    limite_perda_sessao_usd_pendente: '1.005',
    real_ativo: 'sim',
  }, [], 'frxEURUSD', 1510);
  assert.equal(s.limite_perda_diaria_usd, null);
  assert.equal(s.limite_perda_diaria_usd_pendente, null);
  assert.equal(s.limite_perda_sessao_usd, null);
  assert.equal(s.limite_perda_sessao_usd_pendente, null);
  assert.equal(s.real_ativo, false);
});

// --- limiteDiarioEstado: os 3 estados da celula ---

test('limiteDiarioEstado: sem limite quando DESLIGADO', () => {
  assert.deepEqual(lib.limiteDiarioEstado(null, -50), { configurado: false, atingido: false, limite: null });
  assert.deepEqual(lib.limiteDiarioEstado(undefined, null), { configurado: false, atingido: false, limite: null });
  assert.deepEqual(lib.limiteDiarioEstado('0', -50), { configurado: false, atingido: false, limite: null });
  assert.deepEqual(lib.limiteDiarioEstado('abc', -50), { configurado: false, atingido: false, limite: null });
});

test('limiteDiarioEstado: configurado, nao atingido', () => {
  assert.deepEqual(lib.limiteDiarioEstado('10', -2.5), { configurado: true, atingido: false, limite: 10 });
  assert.deepEqual(lib.limiteDiarioEstado('10', 5), { configurado: true, atingido: false, limite: 10 });
  // sem dado do acumulado: configurado, nunca 'atingido' sem numero
  assert.deepEqual(lib.limiteDiarioEstado('10', null), { configurado: true, atingido: false, limite: 10 });
});

test('limiteDiarioEstado: limite atingido na borda e alem dela', () => {
  // borda exata: resultado_dia == -limite atinge
  assert.deepEqual(lib.limiteDiarioEstado('10', -10), { configurado: true, atingido: true, limite: 10 });
  assert.deepEqual(lib.limiteDiarioEstado('10', -12.5), { configurado: true, atingido: true, limite: 10 });
  // um centavo acima da borda nao atinge
  assert.deepEqual(lib.limiteDiarioEstado('10', -9.99), { configurado: true, atingido: false, limite: 10 });
});
