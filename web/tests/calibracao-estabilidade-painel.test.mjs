// Estabilidade da calibracao confianca x acerto no painel (item 12).
// Como rodar: cd web && bash scripts/run_web_tests.sh
// (o script compila lib/relay-painel.ts para /tmp/relay-painel-build,
// caminho que os testes .mjs usam).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const require2 = createRequire(import.meta.url);
const lib = require2('/tmp/relay-painel-build/relay-painel.js');

const trades = [];
const statusBase = { ts_epoch: 1500, stop_dono: false };

function calibracaoValida() {
  return { estavel: true, desvio_split_half: 0.04, desvio_medidor: 0.06, n: 250 };
}

test('validarCalibracaoEstabilidade: entrada valida passa integra (forma exata)', () => {
  const out = lib.validarCalibracaoEstabilidade(calibracaoValida());
  assert.deepEqual(out, calibracaoValida());
});

test('validarCalibracaoEstabilidade: estavel false passa (instavel e veredito, nao erro)', () => {
  const v = calibracaoValida();
  v.estavel = false;
  v.desvio_medidor = 0.14;
  const out = lib.validarCalibracaoEstabilidade(v);
  assert.equal(out.estavel, false);
  assert.equal(out.desvio_medidor, 0.14);
});

test('validarCalibracaoEstabilidade: desvio null = sem dado (split n<200, medidor sem faixa)', () => {
  const v = calibracaoValida();
  v.desvio_split_half = null;
  v.desvio_medidor = null;
  v.n = 150;
  const out = lib.validarCalibracaoEstabilidade(v);
  assert.equal(out.desvio_split_half, null);
  assert.equal(out.desvio_medidor, null);
  assert.equal(out.n, 150);
  assert.equal(out.estavel, true);
});

test('validarCalibracaoEstabilidade: deformado vira null (nunca inventa)', () => {
  const ruins = [
    null, undefined, 42, 'x', [],
    {}, // sem campos
    { ...calibracaoValida(), estavel: 'sim' },
    { ...calibracaoValida(), estavel: 1 },
    { ...calibracaoValida(), desvio_split_half: '0.04' },
    { ...calibracaoValida(), desvio_split_half: -0.01 },
    { ...calibracaoValida(), desvio_split_half: 1.01 },
    { ...calibracaoValida(), desvio_split_half: NaN },
    { ...calibracaoValida(), desvio_medidor: 2 },
    { ...calibracaoValida(), n: -1 },
    { ...calibracaoValida(), n: 1.5 },
    { ...calibracaoValida(), n: '250' },
  ];
  for (const ruim of ruins) assert.equal(lib.validarCalibracaoEstabilidade(ruim), null);
  // campo ausente (undefined) rejeita tudo
  const v1 = calibracaoValida();
  delete v1.desvio_medidor;
  assert.equal(lib.validarCalibracaoEstabilidade(v1), null);
  const v2 = calibracaoValida();
  delete v2.n;
  assert.equal(lib.validarCalibracaoEstabilidade(v2), null);
});

test('adapter: calibracao valida passa; ausente ou deformada vira null', () => {
  const com = lib.adaptRelayStatus({ ...statusBase, calibracao_estabilidade: calibracaoValida() }, trades, 'frxEURUSD', 1510);
  assert.deepEqual(com.calibracao_estabilidade, calibracaoValida());
  const sem = lib.adaptRelayStatus(statusBase, trades, 'frxEURUSD', 1510);
  assert.equal(sem.calibracao_estabilidade, null);
  const ruim = lib.adaptRelayStatus({ ...statusBase, calibracao_estabilidade: { estavel: true } }, trades, 'frxEURUSD', 1510);
  assert.equal(ruim.calibracao_estabilidade, null);
});
