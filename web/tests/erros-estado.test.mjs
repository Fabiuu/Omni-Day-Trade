// cd web && npx tsc lib/erros-painel.ts --outDir /tmp/erros-painel-build --module commonjs --target es2022 --skipLibCheck && node --test tests/erros-estado.test.mjs
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const lib = createRequire(import.meta.url)('/tmp/erros-painel-build/erros-painel.js');

test('vazio so vale como sem erros com leitura service', () => {
  assert.equal(lib.classificaErros(true, 'service', []), 'sem_erros');
  assert.equal(lib.classificaErros(true, 'usuario', []), 'vazio_nao_confirmado');
  assert.equal(lib.classificaErros(true, null, []), 'vazio_nao_confirmado');
});
test('negacao/erro = indisponivel, dados = dados', () => {
  assert.equal(lib.classificaErros(false, 'usuario', []), 'indisponivel');
  assert.equal(lib.classificaErros(true, 'usuario', { detail: 'x' }), 'indisponivel');
  assert.equal(lib.classificaErros(true, 'usuario', [{ papel: 'A' }]), 'dados');
  assert.equal(lib.classificaErros(true, 'service', [{ papel: 'A' }]), 'dados');
});
