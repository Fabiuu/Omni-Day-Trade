// cd web && npx tsc lib/credencial-leitura.ts --outDir /tmp/cred-build --module commonjs --target es2022 --skipLibCheck && node --test tests/credencial-leitura.test.mjs
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const lib = createRequire(import.meta.url)('/tmp/cred-build/credencial-leitura.js');

test('service role presente: comportamento legado', () => {
  const c = lib.escolheCredencialLeitura({ SUPABASE_SERVICE_ROLE_KEY: 'S', SUPABASE_ANON_KEY: 'A' }, 'T');
  assert.deepEqual(c, { apikey: 'S', bearer: 'S', modo: 'service' });
});
test('sem service role: anon + token do usuario', () => {
  const c = lib.escolheCredencialLeitura({ SUPABASE_ANON_KEY: 'A' }, 'T');
  assert.deepEqual(c, { apikey: 'A', bearer: 'T', modo: 'usuario' });
});
test('sem token do usuario nunca cai para anon puro', () => {
  assert.equal(lib.escolheCredencialLeitura({ SUPABASE_ANON_KEY: 'A' }, ''), null);
});
test('sem nada: null (503)', () => {
  assert.equal(lib.escolheCredencialLeitura({}, 'T'), null);
});
