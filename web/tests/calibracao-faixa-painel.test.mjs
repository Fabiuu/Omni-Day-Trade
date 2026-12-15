// Amostra insuficiente por faixa no painel (item 12, follow-up da #395).
// Contrato: a faixa continua exibida com N/prevista/real e ganha o
// marcador "amostra insuficiente" quando n < 30 (MIN_OPS_FAIXA, mesma
// regra da #395 em analysis/calibracao_confianca.py). A faixa nunca
// some: sem filtro na lista de calibracao.
// Como rodar: cd web && bash scripts/run_web_tests.sh
// (o script compila lib/calibracao-faixa-painel.ts para
// /tmp/calibracao-faixa-painel-build, caminho que os testes .mjs usam).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
const lib = createRequire(import.meta.url)('/tmp/calibracao-faixa-painel-build/calibracao-faixa-painel.js');

test('faixa: MIN_OPS_FAIXA e 30, igual a #395', () => {
  assert.equal(lib.MIN_OPS_FAIXA, 30);
});

test('faixa: n < 30 e insuficiente; n = 30 e ok', () => {
  const banda = (n) => ({ faixa: [0.5, 0.6], n, conf_media: 0.55, acerto: 0.5 });
  assert.equal(lib.isFaixaAmostraInsuficiente(banda(0)), true, 'n=0 marca');
  assert.equal(lib.isFaixaAmostraInsuficiente(banda(12)), true, 'n=12 marca');
  assert.equal(lib.isFaixaAmostraInsuficiente(banda(29)), true, 'n=29 marca');
  assert.equal(lib.isFaixaAmostraInsuficiente(banda(30)), false, 'n=30 limite nao marca');
  assert.equal(lib.isFaixaAmostraInsuficiente(banda(120)), false, 'n=120 nao marca');
});

test('faixa: flag do relay honrada quando presente; deformado nao marca', () => {
  assert.equal(lib.isFaixaAmostraInsuficiente({ n: 45, amostra_insuficiente_faixa: true }), true, 'flag true honrada');
  assert.equal(lib.isFaixaAmostraInsuficiente({ n: 12, amostra_insuficiente_faixa: false }), true, 'n<30 marca mesmo com flag false');
  assert.equal(lib.isFaixaAmostraInsuficiente({ n: 45, amostra_insuficiente_faixa: false }), false, 'n>=30 e flag false nao marca');
  for (const ruim of [null, undefined, 42, 'x', [], {}, { n: '12' }, { n: NaN }, { n: null }]) {
    assert.equal(lib.isFaixaAmostraInsuficiente(ruim), false, 'deformado nao marca');
  }
});

test('painel: DESEMPENHO marca amostra insuficiente sem esconder a faixa', () => {
  const src = readFileSync(new URL('../app/config/config-extras.tsx', import.meta.url), 'utf8');
  assert.ok(src.includes("import { isFaixaAmostraInsuficiente } from '../../lib/calibracao-faixa-painel'"), 'helper importado no painel');
  assert.ok(src.includes("{isFaixaAmostraInsuficiente(b) ? ' · amostra insuficiente' : ''}"), 'marcador guardado pelo helper no chip de calibracao');
  assert.ok(src.includes('N={b.n} · prevista {pct(b.conf_media)} · real {pct(b.acerto)}'), 'N/prevista/real intactos no chip');
  assert.ok(src.includes('(d.calibracao || []).map((b: any, i: number) => <span'), 'map sem filtro: nenhuma faixa some');
});
