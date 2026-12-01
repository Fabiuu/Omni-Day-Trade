// Anti-overfit no adaptador relay (fase 1). Rodar como relay-painel.test.mjs:
//   cd web && npx tsc lib/relay-painel.ts --outDir /tmp/relay-painel-build \
//   --module commonjs --target es2022 --skipLibCheck && \
//   node --test tests/relay-painel-anti-overfit.test.mjs
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const lib = createRequire(import.meta.url)('/tmp/relay-painel-build/relay-painel.js');
const base = (ap) => ({ ts_epoch: 1000, aprendizado: ap });
test('anti_overfit passa sanitizado', () => {
  const r = lib.adaptRelayStatus(base({ features: { a: 1.2 }, anti_overfit: { encolhidos: [
    { feature: 'a', w_antes: 1.2, w_depois: 1.1, z: -6 }, { feature: 5, w_antes: 1, w_depois: 1, z: 1 }] } }), [], 'frxEURUSD', 1000);
  assert.deepEqual(r.aprendizado.anti_overfit.encolhidos, [{ feature: 'a', w_antes: 1.2, w_depois: 1.1, z: -6 }]);
});
test('anti_overfit lista vazia vira bloco vazio e ausente fica null', () => {
  const r = lib.adaptRelayStatus(base({ features: { a: 1.2 }, anti_overfit: { encolhidos: [] } }), [], 'frxEURUSD', 1000);
  assert.deepEqual(r.aprendizado.anti_overfit.encolhidos, []);
  const r2 = lib.adaptRelayStatus(base({ features: { a: 1.2 } }), [], 'frxEURUSD', 1000);
  assert.equal(r2.aprendizado.anti_overfit, null);
});
