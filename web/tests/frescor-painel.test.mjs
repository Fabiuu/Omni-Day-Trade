// Como rodar: cd web && npx tsc lib/frescor-painel.ts --outDir /tmp/frescor-build \
//   --module commonjs --target es2022 --skipLibCheck && node --test tests/frescor-painel.test.mjs
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const lib = createRequire(import.meta.url)('/tmp/frescor-build/frescor-painel.js');

test('sem dado nunca mostra PAUSADO, com hora quando houve sinal', () => {
  const r = lib.rotuloRobo({ temDado: false, ehRelay: false, vivo: false, estado: null, execucaoPermitida: false, ultimoSinalEpoch: 1796018400 });
  assert.equal(r.semConexao, true);
  assert.match(r.texto, /^SEM CONEXÃO COM O PC \(último sinal \d\d:\d\d\)$/);
  assert.ok(!r.texto.includes('PAUSADO'));
});
test('nunca houve sinal: sem hora inventada', () => {
  const r = lib.rotuloRobo({ temDado: false, ehRelay: true, vivo: false, estado: null, ultimoSinalEpoch: null });
  assert.equal(r.texto, 'SEM CONEXÃO COM O PC');
});
test('relay com heartbeat velho nao mostra HALT', () => {
  const r = lib.rotuloRobo({ temDado: true, ehRelay: true, vivo: false, estado: 'halt', ultimoSinalEpoch: 1796018400 });
  assert.equal(r.semConexao, true);
  assert.ok(!r.texto.includes('HALT'));
});
test('relay vivo mostra o estado real', () => {
  assert.equal(lib.rotuloRobo({ temDado: true, ehRelay: true, vivo: true, estado: 'halt', ultimoSinalEpoch: 1 }).texto, 'ROBÔ · HALT');
  assert.equal(lib.rotuloRobo({ temDado: true, ehRelay: true, vivo: true, estado: null, ultimoSinalEpoch: 1 }).texto, 'ROBÔ · AGUARDANDO DADOS');
});
test('hora em BRT (UTC-3)', () => {
  assert.equal(lib.horaBRT(1796018400), '03:00'); // 2026-11-30T06:00:00Z
  assert.equal(lib.horaBRT(0), null);
});
