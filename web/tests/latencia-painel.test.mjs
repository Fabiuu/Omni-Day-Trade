// Latencia do caminho de compra no painel (item 13, rev4 fase A).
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

function etapa(n, media, p50, p95, min, max) {
  return { n, media, p50, p95, min, max };
}
function latenciaValida() {
  return {
    janela_ops: 12,
    por_etapa: {
      borda_intencao_s: etapa(12, 1.4, 1.2, 2.8, 0.5, 3.1),
      intencao_preenchimento_s: etapa(12, 0.8, 0.7, 1.9, 0.2, 2.4),
      slippage_preco: etapa(12, 0.00001, 0, 0.00002, -0.00001, 0.00003),
    },
    total: etapa(12, 2.2, 1.9, 4.1, 0.7, 5.0),
    alerta_p95_total_s: 3.0,
    alerta: false,
    conta: 'DEMO',
  };
}

test('validarLatencia: entrada valida passa integra (forma exata)', () => {
  const out = lib.validarLatencia(latenciaValida());
  assert.deepEqual(out, latenciaValida());
});

test('validarLatencia: etapa nula = sem dado; janela 0 sem ops passa', () => {
  const v = latenciaValida();
  v.por_etapa.slippage_preco = null;
  v.total = null;
  v.alerta = null;
  const out = lib.validarLatencia(v);
  assert.equal(out.por_etapa.slippage_preco, null);
  assert.equal(out.total, null);
  assert.equal(out.alerta, null);
  assert.equal(out.janela_ops, 12);
  const vazia = { janela_ops: 0, por_etapa: { borda_intencao_s: null, intencao_preenchimento_s: null, slippage_preco: null }, total: null, alerta_p95_total_s: 3.0, alerta: null, conta: 'DEMO' };
  assert.deepEqual(lib.validarLatencia(vazia), vazia);
});

test('validarLatencia: deformado vira null (nunca inventa)', () => {
  const ruins = [
    null, undefined, 42, 'x', [],
    {}, // sem janela_ops nem por_etapa
    { ...latenciaValida(), janela_ops: -1 },
    { ...latenciaValida(), janela_ops: 1.5 },
    { ...latenciaValida(), janela_ops: '12' },
    { ...latenciaValida(), por_etapa: null },
  ];
  for (const ruim of ruins) assert.equal(lib.validarLatencia(ruim), null);
  // etapa presente mas deformada rejeita tudo
  const v1 = latenciaValida();
  v1.por_etapa.borda_intencao_s = { n: 12, media: 1.4, p50: 1.2, p95: NaN, min: 0.5, max: 3.1 };
  assert.equal(lib.validarLatencia(v1), null);
  const v2 = latenciaValida();
  v2.por_etapa.intencao_preenchimento_s = { n: 12, media: 0.8, p50: 0.7 };
  assert.equal(lib.validarLatencia(v2), null);
  const v3 = latenciaValida();
  v3.total = { n: -1, media: 2.2, p50: 1.9, p95: 4.1, min: 0.7, max: 5.0 };
  assert.equal(lib.validarLatencia(v3), null);
  const v4 = latenciaValida();
  v4.alerta_p95_total_s = 0;
  assert.equal(lib.validarLatencia(v4), null);
  const v5 = latenciaValida();
  v5.alerta_p95_total_s = '3';
  assert.equal(lib.validarLatencia(v5), null);
  const v6 = latenciaValida();
  v6.alerta = 'sim';
  assert.equal(lib.validarLatencia(v6), null);
  // conta invalida vira null (nunca inventa 'DEMO'), o resto passa
  const v7 = latenciaValida();
  v7.conta = 42;
  assert.equal(lib.validarLatencia(v7).conta, null);
  assert.equal(lib.validarLatencia(v7).janela_ops, 12);
});

test('adapter: latencia valida passa; ausente ou deformada vira null', () => {
  const com = lib.adaptRelayStatus({ ...statusBase, latencia: latenciaValida() }, trades, 'frxEURUSD', 1510);
  assert.deepEqual(com.latencia, latenciaValida());
  const sem = lib.adaptRelayStatus(statusBase, trades, 'frxEURUSD', 1510);
  assert.equal(sem.latencia, null);
  const ruim = lib.adaptRelayStatus({ ...statusBase, latencia: { janela_ops: 12 } }, trades, 'frxEURUSD', 1510);
  assert.equal(ruim.latencia, null);
});

test('adapter: alerta true preservado (p95 total acima do limiar)', () => {
  const v = latenciaValida();
  v.alerta = true;
  const out = lib.adaptRelayStatus({ ...statusBase, latencia: v }, trades, 'frxEURUSD', 1510);
  assert.equal(out.latencia.alerta, true);
  assert.equal(out.latencia.alerta_p95_total_s, 3.0);
  assert.equal(out.latencia.total.p95, 4.1);
});
